import type { LibraryApi } from "../api/libraryApi";
import { RulesInUse } from "../components/domain/RulesInUse";
import { useState, type FormEvent } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import type { CheckDataProvider } from "../types/api";
import type { CheckInput, DataState, CheckStartResult, CheckDraftResult } from "../types/domain";
import { INGREDIENT_COUNT_MAX, INGREDIENT_MAX } from "../utils/inputLimits";
import { splitIngredients } from "../utils/ingredients";
import { PageHeader } from "../components/layout/PageHeader";
import { useReviewToast } from "../components/ui/reviewToastContext";
import { AdCheckForm } from "../components/domain/AdCheckForm";
import { Card } from "../components/ui/Card";

const initialInput: CheckInput = { title: "", productType: "", recognitionNo: "", ingredient: "", netWeight: "", shelfLife: "", channel: "", copy: "", attachments: [] };

export function CheckFormPage({ provider, library }: { provider: CheckDataProvider; /** 있으면 오른쪽에 사용 중인 사내 규칙 (12/23) */ library?: LibraryApi }) {
  const { showToast } = useReviewToast();
  const navigate = useNavigate();
  const { search } = useLocation();
  const [value, setValue] = useState<CheckInput>(initialInput);
  const [files, setFiles] = useState<File[]>([]);
  const [errors, setErrors] = useState<Partial<Record<keyof CheckInput, string>>>({});
  const [mutation, setMutation] = useState<DataState<CheckStartResult | CheckDraftResult> | null>(null);
  const pending = mutation?.status === "loading";

  const update = (field: keyof CheckInput, nextValue: string) => {
    setValue((current) => ({ ...current, [field]: nextValue, ...(field === "productType" && nextValue !== "health-functional-food" ? { recognitionNo: "" } : {}) }));
    setErrors((current) => ({ ...current, [field]: undefined }));
  };
  const validate = () => {
    const nextErrors: Partial<Record<keyof CheckInput, string>> = {};
    if (!value.title.trim()) nextErrors.title = "제품명을 입력해 주세요.";
    if (!value.copy.trim()) nextErrors.copy = "광고 문구를 입력해 주세요.";
    if (!value.productType) nextErrors.productType = "식품 분류를 선택해 주세요.";
    if (!value.channel) nextErrors.channel = "게시 채널을 선택해 주세요.";
    const ingredients = splitIngredients(value.ingredient);
    if (ingredients.length > INGREDIENT_COUNT_MAX) nextErrors.ingredient = `원재료는 ${INGREDIENT_COUNT_MAX}개까지 입력할 수 있습니다.`;
    else if (ingredients.some((item) => item.length > INGREDIENT_MAX)) nextErrors.ingredient = `원재료는 하나에 ${INGREDIENT_MAX}자까지 입력할 수 있습니다.`;
    setErrors(nextErrors);
    return Object.keys(nextErrors).length === 0;
  };
  const start = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!validate()) return;
    setMutation({ status: "loading" });
    void provider.startCheck(value).then((result) => {
      setMutation(result);
      if (result.status === "ready") { showToast("info", "심의를 요청했습니다."); navigate(`/checks/${result.data.checkId}${search}`, { state: { reviewNoticePending: true } }); }
      else if (result.status === "error") showToast("error", result.error.message);
      else if (result.status === "not-configured") showToast("error", result.message);
    });
  };
  const updateFiles = (nextFiles: File[]) => {
    setFiles(nextFiles);
    setValue((current) => ({ ...current, attachmentFiles: nextFiles, attachments: nextFiles.map((file) => ({ id: `${file.name}-${file.lastModified}`, name: file.name, size: file.size, type: file.type })) }));
  };

  return <div className="page-stack check-create-page">
    <PageHeader title="광고 문구 검토하기" description="검토할 광고 문구와 식품 분류를 입력합니다." />
    <div className={library ? "check-create-layout" : undefined}>
      <Card className="check-form-card">
        <AdCheckForm value={value} errors={errors} pending={Boolean(pending)} onChange={update} onSubmit={start} files={files} onFilesChange={updateFiles} onCancel={() => navigate(`/${search}`)} />
      </Card>
      {library ? <aside className="check-create-layout__side"><RulesInUse api={library} /></aside> : null}
    </div>
  </div>;
}
