# Muse 장면 프로토콜

Claude 루틴과 Muse가 썰가챠의 구하기 힘든 장면을 주고받는 약속이다. 목적은 영상 형식을 바꾸는 것이 아니라, 범용 스톡·그림이 인물·장소·한국 소품을 틀리게 보여주는 장면만 정확하게 교체하는 것이다.

## 역할

- **Claude**: 소재 취재와 대본을 맡는다. 스톡이나 いらすとや 그림으로 정확히 보여주기 힘든 장면 2~4개를 골라 `visual.muse`로 표시한다.
- **Muse**: 표시된 장면을 생성하고 검수한 뒤 아래 자산 경로로 전달한다. 대본의 사실, 길이, 제목, 목소리, 결말은 바꾸지 않는다.
- **렌더러**: Muse 자산을 최우선으로 쓰고, 늦거나 실패하면 기존 Grok·기관 사진·스톡·그림 화면으로 자동 폴백한다.

2026-12-22까지 길이, 제목 카드와 제목 낭독, 목소리, 질문 없는 결말 등 측정 중인 형식은 바꾸지 않는다. Muse 장면은 0번 제목 카드에 넣지 않는다.

## 대본 표시

```json
"visual": {
  "bg": "restaurant",
  "items": [
    {"type": "illust", "q": ["驚く 男性"], "pos": "center", "size": "l"},
    {"type": "emoji", "text": "💦", "pos": "right", "size": "s"}
  ],
  "video": ["empty restaurant winter", "restaurant tables night"],
  "muse": {
    "prompt": "Photorealistic waist-up shot inside a small Korean restaurant on a cold December evening, a fictional owner in his fifties with short gray hair and a dark green apron holding a disposable heat pack beside empty tables, mildly worried expression, warm window light against blue winter dusk, slow push in, no text, no logo",
    "kind": "image",
    "character": "fictional Korean restaurant owner in his fifties, short gray hair, dark green apron"
  }
}
```

- `prompt`: 영어 15~90단어. **실사 재연이 기본이다** (`photorealistic`·`realistic`·`live-action` 같은 표현 허용). 샷 종류, 가상의 인물 외형, 행동 또는 표정 하나, 한국 맥락의 장소·소품, 조명, 카메라 움직임을 적는다.
- `kind`: 정적인 소품·표정·대비 장면은 `image`, 행동이 이야기의 핵심일 때만 `video`.
- `character`: 같은 인물이 여러 장면에 나오면 나이대·머리·옷을 같은 문구로 반복한다. 실존 인물의 이름이나 닮은 얼굴을 요구하지 않는다.
- **구도·표정 기준**: 전신 정면 포즈와 엄지척은 금지한다. 허리 위 구도를 중심으로, 카메라를 의식하지 않는 자연스러운 행동·표정을 쓴다. 놀람·분노 같은 표정 강도는 한 단계 낮춘다 (과장된 눈·입은 반려 사유). 실제 한국 장소 디테일(골목, 전봇대, 편의점 유리창, 작은 트럭 등)을 넣되 간판 글자는 흐릿하게 둔다.
- 실존 인물 닮음·실명, 브랜드, 로고, 읽을 수 있는 글자는 넣지 않는다. 뉴스·CCTV·블랙박스처럼 실제 사건 영상으로 오해될 표현도 금지한다. 금액·날짜·문구 같은 사실은 생성 이미지에 맡기지 않고 기존 `doc`·`sms`·`price` 소품으로 보여준다.
- 실사 AI 장면이 실제로 렌더링된 영상은 업로드 때 유튜브 합성 콘텐츠 표시(`status.containsSyntheticMedia`)가 자동으로 켜진다. 화면 구석 `재연` 표시도 그대로 유지한다.
- `items`와 `video`/`pic` 폴백은 평소대로 채운다. Muse 자산이 실제로 쓰인 장면에서만 범용 `illust`·`crowd`·`emoji`·`text` 오버레이가 빠지고, `doc`·`sms`·`price`·`warn` 정보 소품은 남는다.
- 한 영상에 Muse 장면은 최대 4개, Grok과 합쳐도 최대 4개다. Grok의 기존 최대 2개 규칙은 그대로다.

어떤 장면을 고를지는 다음 순서로 판단한다.

1. 한국 맥락 소품이 핵심인데 스톡이 엉뚱한 나라·업종을 보여줄 장면: 월급명세서, 내용증명 봉투, 손편지, 주문 알림이 폭주하는 휴대폰 등. 단, 읽어야 하는 글자는 소품 카드가 맡는다.
2. 같은 인물의 표정이나 행동이 이어져야 하는 장면.
3. 반전 숫자를 전후 대비로 보여주는 장면.
4. 국내 장소와 업종이 동시에 맞아야 하는 장면.

설명만 하는 장면, 숫자 카드로 충분한 장면, 이미 정확한 기관 사진이 있는 장면은 Muse로 표시하지 않는다.

## 자산 전달

전달 경로는 두 가지이며, 렌더러는 둘 다 확인한다. `start.json`/`done.json`은 먼저 도착한 쪽을 기준으로 대기를 판단하고, 같은 장면이 양쪽에 있으면 브랜치 경로를 쓴다.

### 1. 브랜치 경로 (Muse 자동화 기본)

Muse VM의 GitHub 커넥터는 UTF-8 텍스트만 푸시할 수 있어 바이너리 장면을 직접 올릴 수 없다. 그래서 장면을 base64 텍스트로 바꿔 전용 브랜치에 올린다.

- 브랜치: `muse-assets` (환경변수 `MUSE_ASSETS_BRANCH`로 변경 가능)
- 저장소: 기본 `01033199305k-stack/issue-shorts` (환경변수 `MUSE_ASSETS_REPO`로 변경 가능)
- 경로: `<script-key>/start.json`, `<script-key>/scene_XX.jpg.b64` (또는 `.png.b64` / `.mp4.b64`), `<script-key>/done.json`
- 렌더러는 `raw.githubusercontent.com`으로 가져와 base64를 디코딩한 뒤 기존 이미지/영상 변환과 깨진 자산 검사를 거친다. 디코딩 실패, 디코딩 후 25MB 초과, 잘못된 파일 이름은 그 장면만 폴백한다.
- 한 번의 푸시로 `start.json`과 장면, `done.json`이 함께 도착해도 동작한다. 다만 생성이 오래 걸리면 `start.json`만 먼저 푸시해 렌더러 대기를 연장한다.

### 2. 릴리스 경로 (PC용)

대본 회차 key가 `2026-12-14-1800`이면 릴리스 태그는 `muse-2026-12-14-1800`이다.

| 자산 | 의미 |
|---|---|
| `start.json` | 작업을 시작했다는 표시. 생성 전에 가장 먼저 올린다. |
| `scene_03.jpg` / `.png` / `.mp4` | 3번 세그먼트 장면. 번호는 대본 세그먼트 인덱스와 같다. |
| `done.json` | 모든 장면 업로드가 끝났다는 표시. 반드시 마지막에 올린다. |

업로드 도우미는 로그인된 `gh` CLI가 있는 PC에서만 동작한다.

```bash
python tools/muse_upload.py --key 2026-12-14-1800 --start-only
python tools/muse_upload.py --key 2026-12-14-1800 scene_03.jpg scene_07.mp4
```

렌더러는 Muse 장면이 표시된 대본에서만 기다린다. 기본값은 시작 표시까지 20분, 완료까지 40분이며 `MUSE_START_WAIT_MIN`, `MUSE_DONE_WAIT_MIN` 환경변수로 조절할 수 있다. Muse와 Grok 대기는 병렬로 진행된다. 시간이 지나면 도착한 장면만 쓰고 나머지는 기존 화면으로 폴백한다.

## Muse 검수 기준

업로드 전에 장면마다 다음을 확인한다.

- 나레이션이 말하는 인물, 장소, 소품, 행동이 한눈에 맞는가.
- 같은 인물의 얼굴·머리·옷이 장면 사이에서 유지되는가.
- 읽을 수 있는 글자, 로고, 실존 인물처럼 보이는 얼굴이 없는가.
- 손가락, 얼굴, 소품 형태가 깨지지 않았는가.
- 핵심 인물과 소품이 패널 가장자리나 자막 영역에서 잘리지 않는가.
- 전신 정면 포즈·엄지척·과장된 표정이 아닌가. 허리 위 구도와 자연스러운 행동인가.
- 실사 질감(피부·옷·장소 디테일)이 다른 장면과 지나치게 동떨어지지 않는가.

하나라도 크게 어긋나면 다시 만들거나 그 장면을 빼고 폴백을 쓴다. 틀린 장면을 억지로 넣는 것보다 기존 화면이 낫다. 화면 구석 표시는 실제 사건 영상이 아니라는 뜻으로 기존 Grok 장면과 같은 `재연`을 쓴다.

## 운영상 남은 확인점

- Muse가 새 대본을 얼마나 빨리 감지해 `start.json`을 올리는지가 실제 적용률을 좌우한다. 머지 전에 검수용 대본 1편으로 감지부터 렌더링까지 시간을 재야 한다.
- 생성 장면이 조회율이나 계속 시청 비율을 실제로 높이는지는 형식 고정 기간이 끝난 뒤 기존 편과 비교해 판단한다. 조회수만으로 인과관계를 단정하지 않는다.
