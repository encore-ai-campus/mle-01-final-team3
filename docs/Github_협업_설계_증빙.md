# Github 협업 증빙 확인 결과

2026년 12월 4일 기준으로 CI 운영, PR을 통한 머지, 설계 문서를 기준으로 작성

## CI

[CI 워크플로](.github\workflows\ci.yml)는 `push`와 `pull_request`에서 실행되도록 설정되어 있고, `test/`, 백엔드 테스트, 프론트엔드 테스트, 빌드, 감사를 포함한다.
실제 실행 근거로 [PR #64](https://github.com/encore-ai-campus/mle-01-final-team3/pull/64)에는 검사 6개 통과, [PR #124](https://github.com/encore-ai-campus/mle-01-final-team3/pull/124)에는 검사 8개 통과가 표시된다.

## PR 기반 머지

[PR #64](https://github.com/encore-ai-campus/mle-01-final-team3/pull/64)와 [PR #124](https://github.com/encore-ai-campus/mle-01-final-team3/pull/124)는 작업 브랜치에서 `main`으로 머지된 기록, 변경 설명, 검사 결과를 보여준다.

## 팀 협업 절차

팀은 폴더 구조 변경 확인, 기능별 브랜치 사용, PR 작성 및 공유와 머지 후 정리, 원본 데이터 보관 위치에 관한 GitHub 협업 규칙을 수립했다. 저장소의 기능별 브랜치와 PR 머지 기록, CI 실행 사례로 일부 이행도 확인된다.

### 결론

GitHub Actions CI, 다수의 PR 머지 기록, 버전이 있는 설계 및 연동 문서를 통해 협업 환경과 설계 산출물의 주요 구성은 확인된다. 다만 PR과 이슈 템플릿, CODEOWNERS는 확인한 저장소 이력에 없고 브랜치 보호 설정과 리뷰 승인 의무화도 증빙되지 않아 **논리적 완결성 확보로 평가하기는 근거가 부족하다.**