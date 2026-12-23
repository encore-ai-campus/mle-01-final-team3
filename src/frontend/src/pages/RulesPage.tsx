import type { LibraryApi } from "../api/libraryApi";
import { PageHeader } from "../components/layout/PageHeader";
import { RulesInUse } from "../components/domain/RulesInUse";
import { LibraryRules } from "./LibraryRules";

/** 사내 규칙 (사이드바 메뉴). 승인 절차라서 자료실 탭에서 따로 뺐다 (12/22 멘토링).
 *  법무는 초안 승인·규칙 관리, 마케팅(readOnly)은 승인된 규칙만 읽는다 (12/23 팀 결정) */
export function RulesPage({ api, readOnly = false }: { api: LibraryApi; readOnly?: boolean }) {
  if (readOnly) return <div className="page-stack library-page">
    <PageHeader title="사내 규칙" description="법무팀이 승인한 규칙입니다. 광고 문구를 쓸 때 함께 확인해 주세요." />
    <RulesInUse api={api} variant="page" />
  </div>;
  return <div className="page-stack library-page">
    <PageHeader title="사내 규칙" description="사례에서 AI가 만든 규칙 초안을 승인하고, 사용 중인 규칙을 관리합니다." />
    <LibraryRules api={api} />
  </div>;
}
