"""RACOI 공개 데이터 원본 수집 모듈.

원본 Excel/JSON은 `데이터/원본`에 보존하고, 수집 이력은 JSONL로 남긴다.
분석용 행 테이블 적재는 이 모듈의 범위가 아니라 다음 DB 이슈에서 수행한다.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urljoin
from xml.etree import ElementTree

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


DEFAULT_BASE_URL = "https://www.racoi.or.kr"
TIMEOUT_SECONDS = 30
KST = timezone(timedelta(hours=9))
SOURCE_FOLDERS = {
    "internet_response_weekly": "인터넷반응_주간",
    "total_response_monthly": "종합반응_월간",
    "program_catalog_monthly": "프로그램_월간목록",
    "comment_analysis": "댓글반응_상세",
}
COMMENT_ENDPOINTS = {
    "comments_rank": "getCommentsTable",
    "positive_comments_rank": "getPositiveCommentsTable",
    "sentiment_trend": "getTrendLineChart",
    "sentiment_distribution": "getTrendDoughnutChart",
    "wordcloud": "getWordCloudChart",
    "network_rank": "getNetworkTable",
    "network_edges": "getNetworkSource",
    "network_nodes": "getNetworkChart",
}


class RacoiCollectionError(RuntimeError):
    """RACOI 응답이 수집 가능한 원본 형식이 아닐 때 발생한다."""


@dataclass
class CollectionResult:
    source_name: str
    dataset_name: str
    collection_status: str
    source_url: str
    collected_at: str
    period_start: str | None
    period_end: str | None
    request_pjseq: int | None
    request_nweek: str | None
    http_status: int | None
    content_type: str | None
    response_format: str | None
    checksum: str | None
    file_path: str | None
    byte_count: int | None
    row_count: int | None
    structure_summary: dict[str, Any] | None
    error_message: str | None = None


def create_session() -> requests.Session:
    retry = Retry(
        total=3,
        connect=3,
        read=3,
        status=3,
        backoff_factor=1.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET", "POST"),
        raise_on_status=False,
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.headers.update({"User-Agent": "BrandCast-RACOI-Collector/1.0"})
    return session


def _now() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def _safe_name(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣._-]+", "_", value).strip("_")


def _all_genre_filters() -> str:
    return json.dumps(
        [{"catId": f"cat00{number}", "isAll": True, "dayPatterns": []} for number in range(1, 5)],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def detect_response_format(content: bytes) -> str:
    stripped = content.lstrip()
    if content.startswith(b"PK\x03\x04"):
        return "xlsx"
    if stripped.startswith((b"{", b"[")):
        return "json"
    if stripped.lower().startswith((b"<!doctype html", b"<html")):
        return "html"
    return "unknown"


def inspect_json(content: bytes) -> tuple[int | None, dict[str, Any]]:
    value = json.loads(content.decode("utf-8-sig"))
    if isinstance(value, list):
        keys = sorted({key for item in value if isinstance(item, dict) for key in item})
        null_fields = sorted({key for item in value if isinstance(item, dict) for key, field in item.items() if field is None})
        return len(value), {"top_level": "list", "fields": keys, "null_fields": null_fields}
    if isinstance(value, dict):
        return None, {"top_level": "object", "fields": sorted(value)}
    return None, {"top_level": type(value).__name__}


def inspect_xlsx(content: bytes) -> tuple[int | None, dict[str, Any]]:
    namespace = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main", "rel": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
    with zipfile.ZipFile(BytesIO(content)) as archive:
        workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        sheets = []
        total_rows = 0
        for index, sheet in enumerate(workbook.findall("main:sheets/main:sheet", namespace), start=1):
            xml_path = f"xl/worksheets/sheet{index}.xml"
            root = ElementTree.fromstring(archive.read(xml_path))
            rows = len(root.findall(".//main:sheetData/main:row", namespace))
            cells = root.findall(".//main:sheetData/main:row/main:c", namespace)
            columns = []
            for cell in cells:
                letters = "".join(character for character in cell.attrib.get("r", "") if character.isalpha())
                number = 0
                for character in letters.upper():
                    number = number * 26 + ord(character) - ord("A") + 1
                columns.append(number)
            merges = len(root.findall(".//main:mergeCells/main:mergeCell", namespace))
            total_rows += rows
            sheets.append({"name": sheet.attrib.get("name"), "worksheet": xml_path, "physical_row_count": rows, "physical_column_count": max(columns, default=0), "merged_cell_count": merges})
    return total_rows, {"workbook_sheet_count": len(sheets), "sheets": sheets}


def content_fingerprint(content: bytes, response_format: str) -> str:
    """서버 생성 시각·JSON 배열 순서처럼 내용과 무관한 차이를 제외해 비교한다."""
    if response_format == "json":
        value = json.loads(content.decode("utf-8-sig"))
        if isinstance(value, list):
            value = sorted(
                value,
                key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            )
        canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()
    if response_format != "xlsx":
        return hashlib.sha256(content).hexdigest()
    digest = hashlib.sha256()
    with zipfile.ZipFile(BytesIO(content)) as archive:
        for name in sorted(archive.namelist()):
            if name == "docProps/core.xml":
                continue
            digest.update(name.encode("utf-8"))
            digest.update(b"\0")
            digest.update(archive.read(name))
    return digest.hexdigest()


class RacoiCollector:
    def __init__(self, project_root: Path, base_url: str = DEFAULT_BASE_URL, session: requests.Session | None = None) -> None:
        self.project_root = Path(project_root)
        self.base_url = base_url.rstrip("/") + "/"
        self.session = session or create_session()
        self.raw_root = self.project_root / "데이터" / "원본"
        self.metadata_path = self.raw_root / "수집_메타데이터.jsonl"
        self._monthly_catalog_pjseqs: set[int] = set()
        self._program_detail_cache: dict[int, dict[str, Any]] = {}

    def _url(self, path: str) -> str:
        return urljoin(self.base_url, path.lstrip("/"))

    def _metadata_rows(self) -> list[dict[str, Any]]:
        if not self.metadata_path.exists():
            return []
        rows = []
        for line in self.metadata_path.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows

    def _append_metadata(self, result: CollectionResult) -> None:
        self.raw_root.mkdir(parents=True, exist_ok=True)
        with self.metadata_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(asdict(result), ensure_ascii=False) + "\n")

    def _failure(self, source_name: str, dataset_name: str, source_url: str, period: str | None, pjseq: int | None, nweek: str | None, response: requests.Response | None, error: Exception | str) -> CollectionResult:
        result = CollectionResult(source_name, dataset_name, "failed", source_url, _now(), period, period, pjseq, nweek, response.status_code if response is not None else None, response.headers.get("Content-Type") if response is not None else None, None, None, None, None, None, None, str(error))
        self._append_metadata(result)
        return result

    def _existing_file(self, row: dict[str, Any]) -> bool:
        path = row.get("file_path")
        normalized = Path(str(path).replace("\\", "/")) if path else None
        return normalized is not None and (self.project_root / normalized).is_file()

    def _save(self, source_name: str, dataset_name: str, source_url: str, period: str | None, pjseq: int | None, nweek: str | None, response: requests.Response, expected_format: str) -> CollectionResult:
        content = response.content
        response_format = detect_response_format(content)
        if not content:
            raise RacoiCollectionError("응답 본문이 비어 있습니다.")
        if response_format == "html":
            raise RacoiCollectionError("HTML 응답입니다. 로그인/오류 페이지 여부를 확인하세요.")
        if response_format != expected_format:
            raise RacoiCollectionError(f"예상 형식은 {expected_format}이지만 {response_format} 응답을 받았습니다.")
        row_count, structure = inspect_xlsx(content) if response_format == "xlsx" else inspect_json(content)
        checksum = hashlib.sha256(content).hexdigest()
        fingerprint = content_fingerprint(content, response_format)
        structure["content_fingerprint"] = fingerprint
        existing = next((row for row in self._metadata_rows() if row.get("collection_status") == "success" and row.get("source_name") == source_name and row.get("dataset_name") == dataset_name and (row.get("checksum") == checksum or (row.get("structure_summary") or {}).get("content_fingerprint") == fingerprint) and self._existing_file(row)), None)
        if existing:
            if existing.get("checksum") != checksum:
                structure["received_checksum"] = checksum
            result = CollectionResult(source_name, dataset_name, "duplicate", source_url, _now(), period, period, pjseq, nweek, response.status_code, response.headers.get("Content-Type"), response_format, existing.get("checksum") or checksum, existing["file_path"], existing.get("byte_count") or len(content), row_count, structure)
            self._append_metadata(result)
            return result
        extension = "xlsx" if response_format == "xlsx" else "json"
        folder = self.raw_root / SOURCE_FOLDERS[source_name]
        folder.mkdir(parents=True, exist_ok=True)
        identity = [dataset_name]
        if pjseq is not None:
            identity.append(f"pjseq-{pjseq}")
        if nweek:
            identity.append(str(nweek))
        identity.append(checksum[:12])
        name = f"{_safe_name('_'.join(identity))}.{extension}"
        target = folder / name
        target.write_bytes(content)
        result = CollectionResult(source_name, dataset_name, "success", source_url, _now(), period, period, pjseq, nweek, response.status_code, response.headers.get("Content-Type"), response_format, checksum, target.relative_to(self.project_root).as_posix(), len(content), row_count, structure)
        self._append_metadata(result)
        return result

    def _post_api(self, path: str, payload: dict[str, Any]) -> requests.Response:
        response = self.session.post(self._url(path), data={"param": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        return response

    def _program_detail(self, pjseq: int) -> dict[str, Any]:
        """공식 상세 응답을 캐시해 주간 목록의 주차형 종료값을 날짜값으로 교정한다."""
        if pjseq not in self._program_detail_cache:
            rows = self._post_api("/kobaco/select/report.pjinfo.do", {"pjseq": pjseq}).json()
            detail = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None
            if detail is None:
                raise RacoiCollectionError(f"프로그램 상세 응답을 확인할 수 없습니다: pjseq={pjseq}")
            self._program_detail_cache[pjseq] = detail
        return self._program_detail_cache[pjseq]

    def latest_periods(self, year: int | None = None) -> dict[str, Any]:
        response = self._post_api("/kobaco/select/report.getLastWeekNMonth.do", {"ordstr": "dfm", "year": year or datetime.now(KST).year})
        data = response.json()
        if isinstance(data, list):
            data = data[0] if data else None
        if not isinstance(data, dict) or not data.get("dfm") or not data.get("mdfm"):
            raise RacoiCollectionError("최신 주간/월간 기간 응답에 필요한 코드가 없습니다.")
        return data

    def _download_excel(self, source_name: str, dataset_name: str, rtype: str, period: str) -> CollectionResult:
        url = self._url("/kobaco/excel/mexceldown.do")
        payload = {"rtype": rtype, "st": period, "ed": period, "datep_st": period, "datep_ed": period, "filterConditions": _all_genre_filters(), "parClassList": "[]", "classList": "[]", "channelList": "[]", "siteList": "[]", "ccSiteList": "[]", "rcOnlySiteList": "[]"}
        response: requests.Response | None = None
        try:
            response = self.session.post(url, data=payload, timeout=TIMEOUT_SECONDS)
            response.raise_for_status()
            return self._save(source_name, dataset_name, url, period, None, None, response, "xlsx")
        except (requests.RequestException, RacoiCollectionError, ValueError, zipfile.BadZipFile) as error:
            return self._failure(source_name, dataset_name, url, period, None, None, response, error)

    def download_weekly_internet_response(self, week_code: str) -> CollectionResult:
        return self._download_excel("internet_response_weekly", f"인터넷반응DB_{week_code}", "1", week_code)

    def download_monthly_total_response(self, month_code: str) -> CollectionResult:
        return self._download_excel("total_response_monthly", f"종합반응DB_{month_code}", "2", month_code)

    def download_monthly_program_catalog(self, month_code: str, week_codes: list[str] | None = None) -> CollectionResult:
        """월간 목록과 수집 대상 주간 목록의 공개 프로그램 식별 메타데이터를 보존한다.

        최신 주차에 처음 등장한 프로그램은 아직 완료 월 목록에 없을 수 있다. 주간
        인터넷반응 화면이 실제로 사용하는 ``getNewIbuzz`` 응답에도 공식 ``pj_seq``와
        프로그램명·채널·방영 상태가 있으므로, 같은 실행에서 수집한 주차의 행을 월간
        카탈로그 응답에 합친다. 이름 유사도나 번호 추정은 사용하지 않는다.
        """
        url = self._url("/kobaco/select/month_report.getTotalResponse.do")
        payload = {
            "ordstr": "pjname",
            "srt": "asc",
            "sday": "",
            "class": None,
            "category": "all",
            "siteList": "[]",
            "ccSiteList": "[]",
            "rcOnlySiteList": "[]",
            "limit": "5000",
            "st": month_code,
            "ed": month_code,
        }
        response: requests.Response | None = None
        try:
            response = self._post_api("/kobaco/select/month_report.getTotalResponse.do", payload)
            rows = response.json()
            if not isinstance(rows, list):
                raise RacoiCollectionError("월간 프로그램 목록 응답이 배열 형식이 아닙니다.")
            merged_rows = []
            for row in rows:
                if isinstance(row, dict):
                    row = dict(row)
                    row["catalog_source"] = "monthly_total_response"
                    if row.get("pj_seq") not in (None, ""):
                        self._monthly_catalog_pjseqs.add(int(row["pj_seq"]))
                merged_rows.append(row)

            for week_code in dict.fromkeys(week_codes or []):
                week_start = datetime.fromisocalendar(int(week_code[:4]), int(week_code[4:]), 1).date()
                month_start = datetime.strptime(month_code, "%Y%m").date().replace(day=1)
                next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
                month_end = next_month - timedelta(days=1)
                weekly_payload = {
                    "catId": "cat001",
                    "ordstr": "cc",
                    "class": None,
                    "st": week_code,
                    "ed": week_code,
                    "sday": "",
                    "category": "all",
                    "filterConditions": _all_genre_filters(),
                    "parClassList": "[]",
                    "channelList": "[]",
                    "siteList": "[]",
                    "ccSiteList": "[]",
                    "rcOnlySiteList": "[]",
                }
                weekly_rows = self._post_api("/kobaco/select/report.getNewIbuzz.do", weekly_payload).json()
                if not isinstance(weekly_rows, list):
                    raise RacoiCollectionError(f"{week_code} 주간 프로그램 목록 응답이 배열 형식이 아닙니다.")
                for row in weekly_rows:
                    if not isinstance(row, dict):
                        continue
                    row = dict(row)
                    if row.get("pj_seq") in (None, ""):
                        continue
                    pjseq = int(row["pj_seq"])
                    if pjseq in self._monthly_catalog_pjseqs and week_start <= month_end:
                        continue
                    detail = self._program_detail(pjseq)
                    row["pjname"] = detail.get("pjname") or row.get("pjname")
                    row["class_name"] = detail.get("class_name") or row.get("class_name")
                    row["cat_name"] = detail.get("catname") or row.get("cat_name")
                    row["onair_date"] = detail.get("onair_startdate") or row.get("onair_date")
                    row["onair_enddate"] = detail.get("onair_enddate") or ""
                    row["catalog_source"] = "weekly_internet_response"
                    row["observed_week"] = week_code
                    merged_rows.append(row)

            response._content = json.dumps(merged_rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            response.headers["Content-Type"] = "application/json; charset=UTF-8"
            rows = merged_rows
            missing_ids = sum(not isinstance(row, dict) or row.get("pj_seq") in (None, "") for row in rows)
            if missing_ids:
                raise RacoiCollectionError(f"월간 프로그램 목록 {missing_ids}행에 pj_seq가 없어 전체를 적재하지 않았습니다.")
            return self._save("program_catalog_monthly", f"RACOI프로그램목록_{month_code}", url, month_code, None, None, response, "json")
        except (requests.RequestException, RacoiCollectionError, ValueError) as error:
            return self._failure("program_catalog_monthly", f"RACOI프로그램목록_{month_code}", url, month_code, None, None, response, error)

    def latest_comment_week(self, pjseq: int) -> str:
        latest = self._post_api("/kobaco/select/report.getLatestCommentDate.do", {"pjseq": pjseq}).json()
        if isinstance(latest, list):
            latest = latest[0] if latest else None
        date = latest.get("date") if isinstance(latest, dict) else None
        if not date and isinstance(latest, dict):
            try:
                date = f"{int(latest['commentyear']):04d}{int(latest['commentmonth']):02d}{int(latest['commentday']):02d}"
            except (KeyError, TypeError, ValueError):
                date = None
        if not date:
            raise RacoiCollectionError("댓글 최신일자를 받지 못했습니다.")
        week = self._post_api("/kobaco/select/report.getWeekInfoByDate.do", {"date": date.replace("-", "")}).json()
        if isinstance(week, list):
            week = week[0] if week else None
        nweek = (week.get("nweek") or week.get("dfm")) if isinstance(week, dict) else None
        if not nweek:
            raise RacoiCollectionError("댓글 주차 코드를 받지 못했습니다.")
        return str(nweek)

    def download_comment_analysis(self, pjseq: int, nweek: str | None = None) -> list[CollectionResult]:
        nweek = nweek or self.latest_comment_week(pjseq)
        results = []
        for dataset_name, endpoint in COMMENT_ENDPOINTS.items():
            url = self._url(f"/kobaco/select/ott.{endpoint}.do")
            payload: dict[str, Any] = {"pjseq": pjseq, "nweek": nweek}
            if endpoint == "getTrendLineChart":
                payload["limit"] = 14
            response: requests.Response | None = None
            try:
                response = self._post_api(f"/kobaco/select/ott.{endpoint}.do", payload)
                results.append(self._save("comment_analysis", dataset_name, url, nweek, pjseq, nweek, response, "json"))
            except (requests.RequestException, RacoiCollectionError, ValueError, zipfile.BadZipFile) as error:
                results.append(self._failure("comment_analysis", dataset_name, url, nweek, pjseq, nweek, response, error))
            time.sleep(0.2)
        return results


def summarize_results(results: list[CollectionResult]) -> dict[str, int]:
    return {status: sum(result.collection_status == status for result in results) for status in ("success", "duplicate", "failed")}
