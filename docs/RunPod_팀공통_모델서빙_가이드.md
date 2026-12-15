# RunPod 팀 공통 판정 모델 서빙 가이드

대상: Qwen2.5-7B-Instruct 기본 모델(alias `qwen25-base`, 어댑터 없음). Pod를 다시 시작해도 같은 주소·모델 이름·API 키로 접속하고, 서버가 죽거나 컨테이너가 초기화돼도 같은 명령으로 복구하는 것이 목표입니다. 이 문서의 스크립트는 준비만 했고, Pod의 설정과 실행 중인 서버는 바꾸지 않았습니다.

## 1. 점검 결과 (2026-12-07, 읽기 전용 SSH)

| 항목 | 확인한 값 |
| --- | --- |
| Pod | `2rv83zdljw019s` (RTX A6000, 메모리 44.7/49.1GB 사용 중) |
| 실행 중인 서버 | `vllm serve …/qwen25-7b/a09a354…` `--host 127.0.0.1 --port 8000 --max-model-len 8192 --served-model-name qwen25-base` (pid 19491) |
| 모델 | `/workspace/runpod-upload-v8_1_candidate_guard_graph/models/qwen25-7b/a09a35458c702b33eeacc393d103063234e8bc28` (revision 고정, 재다운로드 없음) |
| 가상환경 | `/root/.vllm-venv-cp08` (컨테이너 디스크). Python 3.12.3, vLLM 0.11.0, Transformers 4.57.3, PyTorch 2.8.0+cu129. 시스템 torch도 같은 버전이라 `--system-site-packages`로 재생성 가능 |
| 재설치 자료 | `/workspace/cp08-vllm-install/{install.sh, constraints.txt}`, `/workspace/runpod-upload-v8_1_candidate_guard_graph/requirements-vllm.lock`(106줄) |
| API 키 | 서버 프로세스에는 `VLLM_API_KEY`가 있음. 새로 들어온 SSH 셸과 Pod 기본 환경(PID 1)에는 **없음**. 서버가 재시작되면 이 키는 사라집니다 |
| 인증 | 키 없는 요청은 401로 거절됨 확인 |
| 접속 | 로컬 `127.0.0.1:8000`에만 열려 있음. HTTPS 프록시로는 접속 불가 |
| 컨테이너 시작 | `/start.sh`가 `/pre_start.sh`와 `/post_start.sh`(있을 때)를 실행하고 `sleep infinity` |
| 저장소 | `/workspace`는 1PB FUSE(영속), `/root`는 컨테이너 디스크. FUSE에서는 venv 생성(`ensurepip`)이 실패하므로 venv는 `/root`에 둡니다 |

`.env`에서 중복을 찾았습니다(값은 출력하지 않음). `AGENT_MODEL_BASE_URL`이 33행(터널 주소)과 36행(자리표시자 `pod_id-8000…`)에 있고, 둘 다 마지막 줄이 적용됩니다. `AGENT_DATABASE_URL`도 25행과 38행에 값이 다르게 있지만 **수정하지 않고 향후 개선 사항으로 기록**합니다(7절).

시작 명령 호환성도 확인했습니다. `/start.sh`가 있고 실행 가능하며(`-rwxr-xr-x`), 지금 Pod는 사용자 지정 시작 명령 없이 이미지 기본값(`docker-init → nvidia_entrypoint.sh → /start.sh`)으로 시작합니다. `/start.sh`는 nginx, `/pre_start.sh`(있을 때), SSH, Jupyter를 시작한 뒤 `/post_start.sh`(있을 때)를 실행하고 `sleep infinity`로 유지합니다. `/pre_start.sh`와 `/post_start.sh`는 지금 없고 컨테이너 디스크에 있어야 하므로 재시작 후 사라집니다.

## 2. 준비한 것

| 파일 | 역할 |
| --- | --- |
| `src/model/runpod/team_serving.sh` | Pod 안에서 실행. `check`, `status`, `save-key`, `bootstrap`, `start`, `stop`, `restart`, `boot`, `proxy-url`, `lock` |
| `scripts/check_env_duplicates.py` | `.env` 중복 항목 점검(읽기 전용, 값 미출력) |
| `.env.example` | `AGENT_MODEL_*` 안내 갱신 (한 번만 쓰기, 팀 공통 주소) |
| `tests/test_team_serving.py` | 스크립트 문법, 키 없이 시작 거부, 키 파일 권한·미출력·기존 키 보존, 중복 점검 |

`run.sh`, `run_cp08.sh`, 검색기, Supervisor 판정 로직은 바꾸지 않았습니다. `team_serving.sh`의 동작 원칙은 다음과 같습니다.

- 이미 서버가 떠 있으면 `start`는 아무것도 하지 않습니다(팀원 실험 보호).
- 서버는 같은 설정(`--max-model-len 8192`, alias `qwen25-base`)과 `HF_HUB_OFFLINE=1`로 띄워 모델을 다시 내려받지 않습니다. 모델 폴더나 revision이 다르면 시작하지 않습니다.
- `VLLM_HOST`는 기본 `0.0.0.0`이고 키가 없으면 시작을 거부합니다. **키는 RunPod Secret으로 주입한 Pod 환경 변수 `VLLM_API_KEY`가 기본입니다.** 환경 변수가 없을 때만 `/workspace/team-serving/serving.env`(평문, 권한 600)를 읽는 대체 수단이 있고, 공유 볼륨에 평문 키를 두는 방식이라 Secret을 쓸 수 있으면 만들지 않는 것이 좋습니다. 값은 출력하지 않고 명령줄에 올리지 않습니다.
- `bootstrap`은 가상환경이 없을 때만 만들고, 있으면 건드리지 않습니다. 있지만 버전이 틀리면 지우지 않고 멈춥니다.
- `stop`은 이 스크립트가 띄운 서버만 내립니다. 다른 방법으로 띄운 서버(현재 서버)는 `--yes`를 줘야 내립니다.

## 3. 먼저 알아둘 제약

1. **같은 주소는 같은 Pod ID일 때만 유지됩니다.** 프록시 주소는 `https://<Pod ID>-8000.proxy.runpod.net/v1`입니다. Pod를 중지·시작해도 ID는 같지만, 삭제 후 새로 만들면 ID가 바뀌어 주소를 갱신해야 합니다. 고정 주소가 필요하면 이 Pod를 유지하세요.
2. **콘솔에서 포트 노출·환경 변수·시작 명령을 바꾸면 Pod가 재시작될 수 있습니다.** 재시작되면 실행 중인 vLLM이 멈추고 컨테이너 디스크(`/root`)가 초기화될 수 있습니다. 팀원의 v12 실험이 끝난 뒤 한 번에 진행하세요.
3. 이 GPU는 서버가 약 44.7GB를 쓰고 있어 학습이나 다른 모델 서빙과 함께 쓰기 어렵습니다.
4. RunPod HTTP 프록시는 응답이 오래 걸리면 끊깁니다(약 100초). 판정 응답은 평균 6초 안팎이라 문제 없지만, 긴 배치 평가는 SSH 터널을 쓰세요.

## 4. 작업 순서

### A. 지금 해도 되는 단계 (서버와 팀원 실험에 영향 없음)

1. 로컬에서 스크립트를 Pod의 새 폴더로 복사합니다(새 폴더라 기존 파일은 바뀌지 않습니다).
   ```bash
   ssh root@194.68.245.229 -p 22186 -i ~/.ssh/id_ed25519 "mkdir -p /workspace/team-serving"
   scp -P 22186 -i ~/.ssh/id_ed25519 src/model/runpod/team_serving.sh root@194.68.245.229:/workspace/team-serving/
   ```
2. Pod 터미널에서 점검합니다(읽기 전용).
   ```bash
   bash /workspace/team-serving/team_serving.sh check
   bash /workspace/team-serving/team_serving.sh status
   ```
3. **기존 API 키는 그대로 씁니다.** 새 키를 만들지 않습니다. 키는 B-2에서 RunPod Secret에 넣습니다. 서버가 지금 떠 있는 동안은 이 단계에서 할 일이 없습니다. (대체 수단: Secret을 쓸 수 없을 때만, 서버를 띄울 때 키를 export한 터미널에서 `bash /workspace/team-serving/team_serving.sh save-key`로 평문 키 파일을 만들 수 있습니다. 공유 볼륨에 평문이 남으므로 권장하지 않습니다.)
4. 재설치 자료를 남깁니다(현재 가상환경의 `pip freeze`를 새 파일로 저장, 기존 파일은 그대로).
   ```bash
   bash /workspace/team-serving/team_serving.sh lock
   ```
5. 로컬 `.env`의 중복을 정리합니다. 먼저 확인합니다.
   ```bash
   uv run python scripts/check_env_duplicates.py --show-urls
   ```
   팀 공통 서빙 구성이 끝나면 `.env`에는 아래 세 줄만 두고, 개인 SSH 터널 줄은 지우거나 `#`으로 막습니다. 키 값은 채팅·문서에 붙이지 마세요.
   ```
   AGENT_MODEL_BASE_URL=https://2rv83zdljw019s-8000.proxy.runpod.net/v1
   AGENT_MODEL_NAME=qwen25-base
   AGENT_MODEL_API_KEY=<서버의 VLLM_API_KEY와 같은 값>
   ```
   `AGENT_DATABASE_URL`이 두 번 있는 것도 같은 방법으로 정리합니다(어느 줄이 맞는지는 담당자가 정합니다). 실험이 끝나기 전에는 바꾸지 않아도 됩니다. 지금은 환경 변수로 주소를 덮어쓰는 방식으로 우회할 수 있습니다.

### B. 팀원 v12 실험이 끝난 뒤 (서버 재시작 필요)

현재 서버는 `127.0.0.1`에만 열려 있어서, 프록시로 접속하려면 `0.0.0.0`으로 다시 띄워야 합니다.

1. **RunPod 웹 콘솔**: Pod 2rv83zdljw019s → Connect 탭에서 HTTP 서비스 8000이 보이는지 확인합니다. 없으면 Edit Pod에서 `Expose HTTP Ports`에 `8000`을 추가합니다(Pod 재시작이 필요할 수 있음).
2. **RunPod Secret으로 키 주입(기본 방식)**: 콘솔 Settings → Secrets에서 Secret(예: `vllm_api_key`)을 만들고 **값에 현재 서버가 쓰는 기존 키를 입력**합니다(콘솔에 직접 입력하고 채팅·문서에 붙이지 마세요). 그다음 Edit Pod → Environment Variables에 `VLLM_API_KEY` = `{{ RUNPOD_SECRET_vllm_api_key }}`와 `VLLM_HOST` = `0.0.0.0`을 추가합니다. Pod 환경 변수는 SSH 로그인 셸에서도 `/etc/rp_environment`를 통해 보입니다(`/start.sh`가 기록). 비대화형 SSH 명령에서는 `source /etc/rp_environment` 후 실행하세요. 서버가 쓰는 키와 Secret 값이 같아야 Agent `.env`를 바꾸지 않아도 됩니다.
3. **자동 시작(선택, 미검증)**: 현재는 시작 명령이 이미지 기본값(`/start.sh`)입니다. Edit Pod → `Container Start Command`에 아래를 넣으면 Pod가 시작될 때 `boot`를 백그라운드로 실행하고 `exec /start.sh`로 기존 시작 절차를 그대로 이어갑니다. 서버 시작이 실패해도 `/start.sh`(SSH, Jupyter)는 영향받지 않도록 설계했지만, **실제 Pod 시작에서는 검증하지 않았습니다.** 설정 전에 현재 시작 명령이 비어 있음(기본값)을 확인하고, 문제가 생기면 이 칸을 비워 원래대로 되돌립니다.
   ```
   bash -c "nohup bash /workspace/team-serving/team_serving.sh boot > /workspace/team-serving/boot.log 2>&1 & exec /start.sh"
   ```
   자동 시작을 쓰지 않으면 Pod가 시작될 때마다 SSH로 `boot`를 한 번 실행하세요.
4. **서버 올리기** (Pod 터미널):
   - Pod를 재시작하지 않았고 현재 서버만 `0.0.0.0`으로 바꿀 때: `bash /workspace/team-serving/team_serving.sh stop --yes` → `bash /workspace/team-serving/team_serving.sh start`
   - Pod를 재시작했을 때: `bash /workspace/team-serving/team_serving.sh boot` (가상환경이 없으면 `/root`에 다시 만들어 시간이 걸립니다. 수 분에서 십수 분. 모델은 내려받지 않습니다)
5. **서버 확인**: `bash /workspace/team-serving/team_serving.sh status`에서 health 정상, 키 없는 요청 401, alias `qwen25-base`, revision `a09a354…`, 프록시 주소가 나오면 됩니다.

### C. 연결 검증 (로컬, `check_agent_model.py` 사용)

`.env`를 정리한 뒤 저장소 루트에서 실행합니다. 키는 출력되지 않습니다.

```bash
# 1) 프록시 health (키 없이 열려 있음)
curl -s -o /dev/null -w "%{http_code}\n" https://2rv83zdljw019s-8000.proxy.runpod.net/health   # 200
# 2) 인증·모델·판정을 운영 코드 그대로 확인
uv run python scripts/check_agent_model.py                  # 키 없는 요청 거절, 모델 목록, 천연벌꿀 고정 근거 판정
uv run python scripts/check_agent_model.py --repeat 3       # 응답 시간과 결과 일관성
uv run python scripts/check_agent_model.py --live --text "당뇨 예방에 좋은 여주차"   # 검색기 근거로 판정 (선택)
```

통과 기준: 인증 단계에서 키 없는 요청이 401, 모델 목록에 `qwen25-base`, 판정이 SUCCEEDED이고 시간이 수 초 이내입니다. 실패했을 때는 아래 표를 보세요.

## 4-1. 판정 어댑터 함께 띄우기 (2026-12-15 추가)

LoRA v2 판정 어댑터(`adguard-judge-v2`)를 Base와 같은 서버에 함께 올립니다. 서버 하나가 두 이름을 제공하며, 판정은 어댑터, 추천 문구는 Base를 씁니다(판정 어댑터는 판정만 학습해 추천 문구는 Base가 더 낫습니다).

1. 어댑터 폴더를 팀 Pod에 둡니다: `/workspace/team-serving/adapters/adguard-judge-v2/` 안에 `adapter_config.json`, `adapter_model.safetensors`
2. 같은 폴더에서 해시 목록을 만듭니다: `sha256sum adapter_config.json adapter_model.safetensors > SHA256SUMS`
3. `bash team_serving.sh check`에서 `어댑터: adguard-judge-v2 있음 … SHA256SUMS 일치`를 확인합니다
4. `bash team_serving.sh restart` 후 `status`에서 `어댑터: name=adguard-judge-v2 parent=qwen25-base`가 보이면 됩니다
5. Agent `.env`

```
AGENT_MODEL_NAME=adguard-judge-v2
AGENT_SUGGEST_MODEL_NAME=qwen25-base
AGENT_MODEL_FREQUENCY_PENALTY=0.5
```

- 어댑터 폴더가 없거나 `TEAM_SERVING_ADAPTER=off`이면 이전처럼 Base만 올립니다. `.env`의 `AGENT_MODEL_NAME`을 `qwen25-base`로 되돌리면 Base 판정으로 바로 돌아갑니다
- `SHA256SUMS`가 맞지 않거나 어댑터의 기본 모델이 `qwen25-7b`가 아니면 서버를 띄우지 않습니다
- `AGENT_MODEL_FREQUENCY_PENALTY=0.5`는 어댑터의 반복 출력(응답 잘림)을 막습니다. 210행 평가에서 형식 오류가 3건에서 0건이 됐고 판정은 나빠지지 않았습니다

## 5. 복구 절차

| 증상 | 확인 | 조치 |
| --- | --- | --- |
| 서버가 죽음 | `status`에서 health 없음, `logs/vllm-serve.log` | `bash team_serving.sh restart` |
| Pod 재시작 후 접속 안 됨 | `check`에서 가상환경·키 | `bash team_serving.sh boot` |
| 가상환경 소실 | `check`: 가상환경 없음 | `bash team_serving.sh bootstrap` (같은 버전, 모델 재다운로드 없음) |
| 로컬에서 401 | `.env`의 `AGENT_MODEL_API_KEY`와 서버 키 불일치 | 서버 키(키 파일)와 같은 값으로 맞춤. 키를 채팅에 붙이지 말 것 |
| 프록시 502/404 | 8000 HTTP 포트 미노출 또는 서버가 `127.0.0.1`에 열림 | B-1과 `status`에서 호스트 확인 후 `stop --yes`, `start` |
| 주소가 바뀜 | Pod를 새로 만들어 ID가 달라짐 | `proxy-url` 출력으로 `.env`와 이 문서 갱신 |
| 시작 시 “키가 필요합니다” | 환경 변수와 키 파일 둘 다 없음 | A-3 `save-key` |

## 6. 미검증 항목

아래는 이 PR에서 실제 Pod로 확인하지 않았습니다. 처음 실행할 때 결과를 확인하고 이 문서에 반영하세요.

| 항목 | 상태 |
| --- | --- |
| `bootstrap`으로 가상환경을 새로 만드는 경로 | 미검증. 가상환경이 정상일 때 아무것도 하지 않는 경로만 Pod에서 확인했습니다(`check`) |
| `boot`의 자동 시작 연결(Container Start Command) | 미검증. `/start.sh`의 구조와 실행 권한만 확인했습니다 |
| RunPod Secret 주입 후 Pod 환경에서 `VLLM_API_KEY`가 보이는지 | 미검증 |
| `0.0.0.0`으로 띄운 서버를 HTTPS 프록시로 호출 | 미검증(현재 서버는 `127.0.0.1`) |
| `start`/`stop`/`restart`로 실제 서버를 내리고 올리는 동작 | 미검증(현재 서버를 건드리지 않기 위해 실행하지 않음) |
| 스크립트 단위 | `bash -n`, 키 없이 시작 거부, 키 파일 권한·미출력·기존 키 보존, 환경 변수 우선순위를 테스트로 확인 |

## 7. 이번에 하지 않은 것과 향후 개선 사항

- Pod 설정, 환경 변수, 실행 중인 vLLM을 바꾸거나 종료하지 않았습니다. Pod에는 SSH로 읽기 전용 명령과 `check`/`status`만 실행했고 파일을 만들지 않았습니다.
- 모델 재다운로드, 파인튜닝, 기존 실험 데이터·결과 수정, 검색기와 Supervisor 판정 로직 변경은 없습니다.
- 보안 강화(키 교체, 접근 제한, 개발 비밀번호 정리)와 `.env` 실제 수정은 프로젝트 최종 마무리 단계로 미뤘습니다.

향후 개선 사항(수정하지 않고 기록만): ① `.env`의 `AGENT_DATABASE_URL`이 25행과 38행에 다른 값으로 중복됨, ② `AGENT_MODEL_BASE_URL` 중복 정리, ③ 평문 키 파일 대체 수단 제거 여부, ④ Secret 값 교체 절차.
