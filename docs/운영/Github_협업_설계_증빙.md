# Github 협업 증빙 확인 결과

2026년 12월 4일 기준 CI 운영, PR을 통한 머지, 설계 문서를 확인하고, 12월 5일 브랜치 Ruleset 설정 내용을 추가했다.

## CI

[CI 워크플로](../../.github/workflows/ci.yml)는 `push`와 `pull_request`에서 실행되도록 설정되어 있고, `test/`, 백엔드 테스트, 프론트엔드 테스트, 빌드, 감사를 포함한다.
실제 실행 근거로 [PR #64](https://github.com/encore-ai-campus/mle-01-final-team3/pull/64)에는 검사 6개 통과, [PR #124](https://github.com/encore-ai-campus/mle-01-final-team3/pull/124)에는 검사 8개 통과가 표시된다.

## PR 기반 머지

[PR #64](https://github.com/encore-ai-campus/mle-01-final-team3/pull/64)와 [PR #124](https://github.com/encore-ai-campus/mle-01-final-team3/pull/124)는 작업 브랜치에서 `main`으로 머지된 기록, 변경 설명, 검사 결과를 보여준다.

## 브랜치 Ruleset

2026년 12월 5일 팀원이 `main` 보호를 위한 GitHub 브랜치 Ruleset을 설정했다고 공유했다. 공유된 설정 화면에서는 브랜치 삭제 제한(`Restrict deletions`), 강제 푸시 차단(`Block force pushes`), 병합 전 PR 요구(`Require a pull request before merging`), PR 승인 1명(`Required approvals: 1`)이 선택되어 있었다. 설정 내용과 적용 상태는 [저장소 Rulesets 설정](https://github.com/encore-ai-campus/mle-01-final-team3/settings/rules)에서 확인할 수 있다. 이 문서는 설정 후 실제 병합 차단 동작이나 필수 CI 검사 지정 여부까지 검증한 기록은 아니다.

## 팀 협업 절차

팀은 폴더 구조 변경 확인, 기능별 브랜치 사용, PR 작성 및 공유와 머지 후 정리, 원본 데이터 보관 위치에 관한 GitHub 협업 규칙을 수립했다. 저장소의 기능별 브랜치와 PR 머지 기록, CI 실행 사례로 일부 이행도 확인된다.

### 결론

GitHub Actions CI, 다수의 PR 머지 기록, 버전이 있는 설계 및 연동 문서, 팀원이 공유한 브랜치 Ruleset 설정 화면을 통해 협업 환경과 설계 산출물의 주요 구성은 확인된다. 다만 PR과 이슈 템플릿, CODEOWNERS는 확인한 저장소 이력에 없고, Ruleset의 실제 적용 동작과 필수 CI 검사 지정 여부는 확인하지 않았다. 따라서 **논리적 완결성 확보로 평가하기에는 추가 근거가 필요하다.**
