# 백엔드 자동 배포 (GitHub Actions → SSM → EC2)

`main`에 병합되고 CI가 통과하면 EC2의 백엔드·Agent·워커가 새 코드로 바뀐다. 화면은 지금처럼 Vercel이 따로 배포한다.

## 흐름

```text
main 병합 → CI 통과 → deploy.yml → OIDC 임시 권한 → SSM 문서 Cosafy-Deploy → EC2: docker/deploy.sh
```

## 키 유출을 막는 방식

- **GitHub에 AWS 키를 저장하지 않는다.** 배포할 때마다 OIDC로 1시간짜리 임시 권한을 받는다.
- **`main`에서 돈 워크플로만 권한을 받는다.** 다른 브랜치나 포크에서는 발급이 거절된다([신뢰 정책](../../docker/aws/github-deploy-trust-policy.json)).
- **받은 권한으로 할 수 있는 일은 하나뿐이다.** EC2 한 대에 `Cosafy-Deploy` 문서를 보내고 결과를 읽는 것([권한 정책](../../docker/aws/github-deploy-permissions.json)). EC2 생성, 결제 변경, 다른 서비스 접근은 할 수 없다.
- **문서가 받는 값도 제한한다.** 커밋 SHA(16진수 40자)와 true/false만 받으므로 임의 명령을 끼워 넣을 수 없다.
- **SSH 22번 포트를 열 필요가 없다.**

## 처음 한 번 설정 (AWS 담당)

`<ACCOUNT_ID>`, `<REGION>`, `<INSTANCE_ID>`는 실제 값으로 바꾼다. 서버 코드는 `/opt/cosafy/deploy`, 도커는 root가 켠다.

**1. EC2가 SSM에 연결돼 있는지 확인**
- Systems Manager → 플릿 관리자(Fleet Manager)에 인스턴스가 "온라인"으로 보이면 된다(12/21 이전 작업 때 이미 연결함).

**2. EC2 서버 준비** (Systems Manager → Session Manager로 접속, `sudo -i`)
- `cd /opt/cosafy/deploy && git branch --show-current && git fetch origin main` 으로 `main`인지, `fetch`가 비밀번호 없이 되는지 확인한다.

**3. GitHub OIDC 공급자 등록** (계정에 한 번)
- IAM → 자격 증명 공급자 → 공급자 추가 → OpenID Connect
- 공급자 URL `https://token.actions.githubusercontent.com`, 대상 `sts.amazonaws.com`

**4. SSM 문서 만들기**
- Systems Manager → 문서 → 문서 생성 → 명령 또는 세션
- 이름 `Cosafy-Deploy`, 형식 YAML, [ssm-deploy-document.yaml](../../docker/aws/ssm-deploy-document.yaml) 내용을 붙여 넣는다.

**5. 배포 역할 만들기**
- IAM → 역할 → 역할 생성 → 사용자 지정 신뢰 정책: [github-deploy-trust-policy.json](../../docker/aws/github-deploy-trust-policy.json)
- 이 조직은 GitHub가 보내는 `sub`에 조직·저장소 고유 번호를 붙인다(`encore-ai-campus@292992870/mle-01-final-team3@1464814693`). 번호 없이 적으면 `AssumeRoleWithWebIdentity`가 거절된다. 실제 값은 CloudTrail의 거절 기록(`AssumeRoleWithWebIdentity`) `principalId`에서 확인한다.
- 권한은 AWS 관리형 정책을 붙이지 않는다. 인라인 정책으로 [github-deploy-permissions.json](../../docker/aws/github-deploy-permissions.json)만 넣는다.
- 역할 이름 예: `cosafy-github-deploy`. 만든 뒤 역할 ARN을 복사한다.

**6. GitHub 저장소 변수 등록**
- Settings → Secrets and variables → Actions → **Variables** 탭 (비밀값이 아니라 Variables로 충분하다)

| 이름 | 값 |
| --- | --- |
| `AWS_DEPLOY_ROLE_ARN` | 5번의 역할 ARN |
| `AWS_REGION` | EC2 리전 (예: `ap-northeast-2`) |
| `EC2_INSTANCE_ID` | `i-`로 시작하는 인스턴스 ID |
| `DEPLOY_ENABLED` | 비워 두면 켜짐. `false`면 자동 배포를 멈춘다 |

**7. 첫 시험** (병합 뒤 서버에서 한 번 `git pull`로 `docker/deploy.sh`를 받아 둔 다음)
- Actions → Deploy backend → Run workflow (`main`) 으로 수동 실행해 성공하는지 본다.

## 평소 사용

| 상황 | 할 일 |
| --- | --- |
| 보통 PR | 병합만 하면 된다 |
| 마이그레이션 파일이 든 PR | 병합 후 자동 배포는 멈춘다 → alembic upgrade 실행 → Actions에서 수동 실행, `alembic 실행 완료` 체크 |
| 시연 중 | `DEPLOY_ENABLED=false`로 두고, 끝나면 지운다 |
| `.env`·색인 변경 | 자동 아님. 서버에서 고치고 `docker compose -f docker/compose.yaml -f docker/compose.aws.yaml restart` |
| 배포 실패 | Actions 실행 기록에 서버 로그가 찍힌다. 서버 코드는 그대로이거나 새 코드로 바뀐 채 컨테이너만 실패한 상태다 |

`docker/deploy.sh`를 고치면 그다음 배포부터 적용된다.
