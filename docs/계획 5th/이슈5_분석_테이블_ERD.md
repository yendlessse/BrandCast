# 이슈 5 분석용 테이블 ERD

> raw 원본은 수정하지 않고, 이 문서의 분석 테이블은 `노트북/02_데이터_적재_품질_및_전처리.ipynb` SQL로 재생성한다.
> 분석용 테이블의 컬럼명과 상태값은 한국어를 사용한다. 테이블명과 제약조건 이름, 원본(`raw_*`) 테이블의 컬럼명은 영문 snake_case를 그대로 유지한다.

```mermaid
erDiagram
    analysis_program ||--o{ analysis_program_weekly : "프로그램_ID"
    analysis_program ||--o{ analysis_program_monthly : "프로그램_ID"

    analysis_program {
      bigint 프로그램_ID PK "내부 식별자"
      bigint RACOI_프로그램_번호 "공통 pj_seq/pjseq"
      date 방송_시작일 "RACOI 시작일"
      date 원본_방영종료일값 "RACOI 원본 날짜값(의미 미확인)"
      string 방영_상태 "RACOI status 원문 복사"
      string 방영_판정 "Q1 분석용 파생 판정; 종료추정은 확정 아님"
      string 메타데이터_최종_수집월 "목록 스냅샷 기준월"
      string 메타데이터_매핑_상태 "정상·미매핑·다중후보"
      string 프로그램명 "대표 표기"
      string 정규화_프로그램명 "식별 키"
      string 채널명 "대표 표기"
      string 정규화_채널명 "식별 키"
      boolean 주간자료_보유여부 "주간 원천"
      boolean 월간자료_보유여부 "월간 원천"
      boolean 댓글매핑_보유여부 "댓글 매핑"
      string 식별_상태 "식별 기준"
    }
    analysis_program_weekly {
      bigint 프로그램_ID PK, FK "프로그램"
      string 주차_코드 PK "완료 주차"
      date 주차_시작일 "월요일"
      date 주차_종료일 "일요일"
      decimal 게시글_수 "시청자 게시글"
      decimal 댓글_수 "시청자 댓글"
      decimal 가구_시청률 "가구 시청률"
      string 품질_상태 "품질 판정"
    }
    analysis_program_monthly {
      bigint 프로그램_ID PK, FK "프로그램"
      string 월_코드 PK "완료 월"
      date 월_시작일 "1일"
      date 월_종료일 "말일"
      decimal 게시글_수 "시청자 게시글"
      decimal TV_가구_시청자_수 "가구 시청자"
      decimal TV_가구_시청률 "가구 시청률"
      string 플랫폼_단위_상태 "단위 확인"
      string 품질_상태 "품질 판정"
    }
    analysis_keyword_weekly {
      bigint 키워드_행_ID PK "행 식별자"
      bigint 프로그램_ID "매핑 프로그램"
      bigint 댓글_프로그램_번호 "댓글 API 번호"
      string 주차_코드 "응답 주차"
      string 자료유형명 "원본 자료 유형"
      string 키워드 "키워드"
      decimal 빈도 "언급 빈도"
      string 품질_상태 "품질 판정"
    }
    analysis_sentiment_weekly {
      bigint 감성_행_ID PK "행 식별자"
      bigint 프로그램_ID "매핑 프로그램"
      bigint 댓글_프로그램_번호 "댓글 API 번호"
      string 응답_주차_코드 "응답 주차"
      decimal 긍정_비율 "긍정"
      decimal 부정_비율 "부정"
      string 품질_상태 "품질 판정"
    }
    analysis_keyword_edge {
      bigint 연관어_행_ID PK "행 식별자"
      bigint 프로그램_ID "매핑 프로그램"
      bigint 댓글_프로그램_번호 "댓글 API 번호"
      string 주차_코드 "요청 주차"
      string 시작_키워드 "출발"
      string 연결_키워드 "도착"
      decimal 빈도 "동시 출현 빈도"
      string 품질_상태 "품질 판정"
    }
```

RACOI 프로그램 목록의 `pj_seq`, 상세 페이지·댓글 API의 `pjseq`, 댓글 수집 이력의 `request_pjseq`는 같은 프로그램 식별번호다. 프로그램 테이블에서는 `RACOI_프로그램_번호`로 저장하며, 댓글 분석 테이블의 `댓글_프로그램_번호`와 정확한 번호 일치가 확인될 때 `프로그램_ID`를 연결한다.

## raw 원본에서의 유입

| 분석 테이블 | raw 원본 | 생성 방식 |
|---|---|---|
| `analysis_program` | `raw_internet_response`, `raw_total_response`, `raw_program_catalog_monthly` | 프로그램명·채널의 기호·공백을 정리한 조합을 프로그램 1개로 만들고 월간·주간 공식 목록의 고유 `pj_seq`를 연결한다. 이름·채널 정확 일치를 우선하며, 합산 채널 표기와 확인된 RACOI 원문 표기 충돌만 제한적으로 보완한다. |
| `analysis_program_weekly` | `raw_internet_response` | 프로그램·주차별로 내용 지문이 하나일 때만 원본 수치를 숫자형으로 변환한다. 서로 다른 내용이면 충돌 상태와 NULL 수치로 남긴다. |
| `analysis_program_monthly` | `raw_total_response` | 프로그램·월별로 같은 규칙을 적용한다. 주간 값으로 바꾸지 않으며 플랫폼 단위는 미확인 상태를 유지한다. |
| `analysis_keyword_weekly` | `raw_comment_keyword` | 키워드 배열 객체 하나를 한 행으로 보존한다. |
| `analysis_sentiment_weekly` | `raw_comment_sentiment` | 감성 배열 객체 하나를 한 행으로 보존하고 긍정·부정 비율 합계를 검사한다. |
| `analysis_keyword_edge` | `raw_comment_network` | 네트워크 배열 객체 하나를 한 행으로 보존한다. |

댓글 분석 테이블의 `프로그램_ID`는 댓글 원본의 `request_pjseq`와 `analysis_program.RACOI_프로그램_번호`가 정확히 같을 때 연결한다. 연결되지 않은 행은 댓글 0건이 아니라 **프로그램 식별번호 매핑 근거 미확보** 상태다.

## 전체 컬럼: 영문 물리명 → 한국어 컬럼명

전처리 SQL을 고칠 때는 아래 대응을 기준으로 한다. 왼쪽은 변경 전 영문 컬럼명이고, 오른쪽이 현재 분석 테이블의 컬럼명이다. 원본 테이블에 같은 이름이 있는 컬럼은 *표시* 했다. 그 이름이 `raw_*`를 가리킬 때는 영문을 그대로 쓰고, 분석 테이블을 가리킬 때만 한국어로 쓴다.

### `analysis_program` — 프로그램 식별

| 변경 전 | 현재 | 의미 |
|---|---|---|
| `program_id` | `프로그램_ID` | 내부 식별자 (PK, AUTO_INCREMENT) |
| `pjseq` | `RACOI_프로그램_번호` | 월간·주간 목록, 상세 페이지와 댓글 API가 공유하는 RACOI 프로그램 번호. 미매핑 시 NULL |
| `program_name` * | `프로그램명` | 표시용 원본 표기 |
| `normalized_program_name` | `정규화_프로그램명` | 식별용 정규화 표기 (UNIQUE) |
| `channel_name` * | `채널명` | 표시용 원본 표기 |
| `normalized_channel_name` | `정규화_채널명` | 식별용 정규화 표기 (UNIQUE) |
| `first_weekly_period` | `주간_최초_기간` | 주간 자료 최초 관측 기간 코드 |
| `last_weekly_period` | `주간_최종_기간` | 주간 자료 최종 관측 기간 코드 |
| `first_monthly_period` | `월간_최초_기간` | 월간 자료 최초 관측 기간 코드 |
| `last_monthly_period` | `월간_최종_기간` | 월간 자료 최종 관측 기간 코드 |
| `has_weekly_data` | `주간자료_보유여부` | 주간 원천 보유 |
| `has_monthly_data` | `월간자료_보유여부` | 월간 원천 보유 |
| `has_comment_data` | `댓글매핑_보유여부` | 댓글 매핑 확보. FALSE는 미매핑이며 댓글 0건이 아니다 |
| `mapping_status` | `식별_상태` | 식별 기준 기록 |

### `analysis_program_weekly` — 프로그램·주차

| 변경 전 | 현재 | 변경 전 | 현재 |
|---|---|---|---|
| `program_id` | `프로그램_ID` | `post_share` | `게시글_점유율` |
| `week_code` | `주차_코드` | `comment_share` | `댓글_점유율` |
| `week_start_date` | `주차_시작일` | `video_view_share` | `영상조회_점유율` |
| `week_end_date` | `주차_종료일` | `news_share` | `뉴스_점유율` |
| `post_count` | `게시글_수` | `media_video_share` | `미디어영상_점유율` |
| `comment_count` | `댓글_수` | `household_viewer_count` | `가구_시청자_수` |
| `video_view_count` | `영상조회_수` | `viewer_2049_count` | `시청자2049_수` |
| `news_count` | `뉴스_수` | `household_rating` | `가구_시청률` |
| `media_video_count` | `미디어영상_수` | `rating_2049` | `시청률2049` |
| `source_checksum` * | `원본_체크섬` | `quality_status` | `품질_상태` |

### `analysis_program_monthly` — 프로그램·월

반응 건수 다섯 열(`게시글_수`, `댓글_수`, `영상조회_수`, `뉴스_수`, `미디어영상_수`)과 `원본_체크섬`·`품질_상태`는 주간과 같다. 월간 고유 열은 다음과 같다.

| 변경 전 | 현재 | 변경 전 | 현재 |
|---|---|---|---|
| `month_code` | `월_코드` | `tv_household_rating` | `TV_가구_시청률` |
| `month_start_date` | `월_시작일` | `tv_individual_rating` | `TV_개인_시청률` |
| `month_end_date` | `월_종료일` | `tv_male_rating` | `TV_남성_시청률` |
| `tv_household_viewer_count` | `TV_가구_시청자_수` | `tv_female_rating` | `TV_여성_시청률` |
| `tv_individual_viewer_count` | `TV_개인_시청자_수` | `tv_age10_rating` | `TV_10대_시청률` |
| `tv_male_viewer_count` | `TV_남성_시청자_수` | `tv_age20_rating` | `TV_20대_시청률` |
| `tv_female_viewer_count` | `TV_여성_시청자_수` | `tv_age30_rating` | `TV_30대_시청률` |
| `tv_age10_viewer_count` | `TV_10대_시청자_수` | `tv_age40_rating` | `TV_40대_시청률` |
| `tv_age20_viewer_count` | `TV_20대_시청자_수` | `tv_age50_rating` | `TV_50대_시청률` |
| `tv_age30_viewer_count` | `TV_30대_시청자_수` | `tv_vod_value` * | `TV_VOD_값` |
| `tv_age40_viewer_count` | `TV_40대_시청자_수` | `pc_live_value` * | `PC_실시간_값` |
| `tv_age50_viewer_count` | `TV_50대_시청자_수` | `pc_vod_value` * | `PC_VOD_값` |
| `platform_unit_status` | `플랫폼_단위_상태` | `mobile_live_value` * | `모바일_실시간_값` |
| | | `mobile_vod_value` * | `모바일_VOD_값` |

시청자 수와 시청률은 단위가 달라 같은 축에서 비교하지 않는다. 플랫폼 지표 다섯 열은 단위 확인 전까지 `플랫폼_단위_상태`가 `단위미확인`이며 후보 비교에 쓰지 않는다.

### 댓글 분석 테이블 세 개

| 변경 전 | 현재 | 쓰이는 테이블 |
|---|---|---|
| `keyword_row_id` | `키워드_행_ID` | 키워드 (PK) |
| `sentiment_row_id` | `감성_행_ID` | 감성 (PK) |
| `edge_row_id` | `연관어_행_ID` | 연관어 (PK) |
| `program_id` | `프로그램_ID` | 세 테이블 공통. 현재 NULL |
| `pjseq` | `댓글_프로그램_번호` | 세 테이블 공통 |
| `week_code` | `주차_코드` | 키워드·연관어 |
| `request_week_code` | `요청_주차_코드` | 감성 |
| `response_week_code` | `응답_주차_코드` | 감성 |
| `dataset_name` * | `자료유형명` | 세 테이블 공통 |
| `rank_value` * | `순위` | 키워드·연관어 |
| `keyword_text` * | `키워드` | 키워드 |
| `frequency_value` * | `빈도` | 키워드(언급 빈도)·연관어(동시 출현 빈도) |
| `sentiment_type_code` * | `감성유형_코드` | 키워드 |
| `positive_ratio` | `긍정_비율` | 감성 |
| `negative_ratio` | `부정_비율` | 감성 |
| `source_keyword` * | `시작_키워드` | 연관어 |
| `target_keyword` * | `연결_키워드` | 연관어 |
| `source_checksum` * | `원본_체크섬` | 세 테이블 공통 |
| `quality_status` | `품질_상태` | 세 테이블 공통 |

`빈도`는 키워드 테이블에서는 언급 빈도, 연관어 테이블에서는 두 키워드의 동시 출현 빈도를 뜻한다. 두 테이블의 행 단위가 다르므로 같은 열로 묶어 비교하지 않는다.

## 상태값

상태 열에는 아래 한국어 값만 들어간다. 값이 늘어나면 이 표와 노트북 SQL을 함께 고친다.

| 변경 전 | 현재 | 들어가는 열 | 의미 |
|---|---|---|---|
| `valid` | `정상` | `품질_상태` | 아래 어느 조건에도 해당하지 않음 |
| `conflicting_source_version` | `원본버전충돌` | `품질_상태` | 같은 프로그램·기간에 내용이 다른 원본이 둘 이상. 수치는 NULL |
| `numeric_conversion_failed` | `숫자변환실패` | `품질_상태` | 값이 숫자 형식이 아니어서 변환하지 않음. 수치는 NULL |
| `missing_keyword` | `키워드결측` | `품질_상태` | 키워드 문자열이 비어 있음 |
| `missing_source_keyword` | `시작키워드결측` | `품질_상태` | 연관어의 출발 키워드가 비어 있음 |
| `ratio_sum_unexpected` | `비율합계이상` | `품질_상태` | 긍정+부정 비율 합이 1에서 `0.000001`보다 많이 벗어남 |
| `name_channel_normalized` | `이름채널정규화` | `식별_상태` | 정규화 프로그램명·채널 정확 일치를 우선하고, 공식 번호가 하나인 합산 채널 표기와 확인된 원문 별칭만 보완해 식별 |
| `unit_unverified` | `단위미확인` | `플랫폼_단위_상태` | 플랫폼 지표의 원본 단위를 확인하지 못함 |

## 한국어 식별자 사용 조건

- 데이터베이스와 테이블의 문자셋은 `utf8mb4`, 조합은 `utf8mb4_unicode_ci`다. 한국어 컬럼명은 이 조건에서만 쓴다.
- 한국어로 바꾼 범위는 분석 테이블의 컬럼명과 상태값뿐이다. 테이블명, 외래키·유니크키 이름, CTE 이름, `payload_variant_count`·`source_grain`처럼 원본에서 파생된 중간 계산 열은 영문 snake_case를 유지한다.
- `프로그램명`, `채널명`, `자료유형명`, `순위`, `키워드`, `빈도`, `감성유형_코드`, `시작_키워드`, `연결_키워드`, `원본_체크섬`, `TV_VOD_값`, `PC_실시간_값`, `PC_VOD_값`, `모바일_실시간_값`, `모바일_VOD_값`는 원본 테이블에도 같은 뜻의 영문 컬럼이 있다. SQL을 고칠 때 `raw_*`를 읽는 자리에는 영문 컬럼명을, 분석 테이블에 쓰는 자리에는 한국어 컬럼명을 써야 한다. 이 구분이 틀리면 조회는 되지만 다른 열을 읽게 된다.
