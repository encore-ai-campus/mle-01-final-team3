import { useState, type ChangeEvent, type FormEvent } from "react";
import type { CheckInput } from "../../types/domain";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";
import { SelectMenu } from "../ui/SelectMenu";
import { PRODUCT_FACT_MAX } from "../../utils/inputLimits";

type CheckField = Exclude<keyof CheckInput, "attachments">;
type CheckErrors = Partial<Record<CheckField, string>>;

interface AdCheckFormProps {
  value: CheckInput;
  errors: CheckErrors;
  pending: boolean;
  onChange: (field: CheckField, value: string) => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  files: File[];
  onFilesChange: (files: File[]) => void;
  onCancel?: () => void;
}

const allowedExtensions = ["pdf", "docx", "xlsx"];
const maxTotalBytes = 10 * 1024 * 1024;

export function AdCheckForm({ value, errors, pending, onChange, onSubmit, files, onFilesChange, onCancel }: AdCheckFormProps) {
  const [fileError, setFileError] = useState<string | null>(null);
  const errorMessages = Object.values(errors).filter((message): message is string => Boolean(message));
  const update = (field: CheckField) => (event: ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => onChange(field, event.target.value);
  const updateFiles = (event: ChangeEvent<HTMLInputElement>) => {
    const selected = Array.from(event.target.files ?? []);
    const invalid = selected.find((file) => !allowedExtensions.includes(file.name.split(".").pop()?.toLowerCase() ?? ""));
    event.target.value = "";
    if (invalid) { setFileError(`${invalid.name}은(는) 첨부할 수 없는 형식입니다.`); return; }
    if ([...files, ...selected].reduce((total, file) => total + file.size, 0) > maxTotalBytes) {
      setFileError("첨부 파일은 합계 10MB까지 가능합니다.");
      return;
    }
    setFileError(null);
    onFilesChange([...files, ...selected]);
  };
  const removeFile = (file: File) => { setFileError(null); onFilesChange(files.filter((item) => item !== file)); };

  const fieldError = (field: CheckField) => errors[field] ? <small id={`check-${field}-error`} className="field__error">{errors[field]}</small> : null;
  const invalid = (field: CheckField) => ({ "aria-invalid": Boolean(errors[field]), "aria-describedby": errors[field] ? `check-${field}-error` : undefined });
  const totalBytes = files.reduce((total, file) => total + file.size, 0);

  return <form className="check-form" onSubmit={onSubmit} noValidate>
    {/* 화면에서는 칸마다 아래에 안내하고(시안 M-9), 화면 읽기 프로그램에는 한 번에 알린다 */}
    {errorMessages.length > 0 ? <div className="sr-only" role="alert">{errorMessages.join(" ")}</div> : null}
    <div className="field">
      <div className="check-form__label-row"><label htmlFor="check-title">제품명<b className="required-mark" aria-hidden="true">*</b></label><span className="check-form__required"><span aria-hidden="true">*</span> 표시는 필수 입력 항목입니다.</span></div>
      <input id="check-title" value={value.title} onChange={update("title")} placeholder="예: 저당 에너지바" aria-required="true" {...invalid("title")} />
      {fieldError("title")}
    </div>
    <div className="field">
      <label htmlFor="check-copy">광고 문구<b className="required-mark" aria-hidden="true">*</b></label>
      <textarea id="check-copy" value={value.copy} onChange={update("copy")} rows={7} maxLength={2000} placeholder="검토할 광고 문구를 입력해 주세요." aria-required="true" {...invalid("copy")} />
      {errors.copy ? <small id="check-copy-error" className="field__error field__error--inline">{errors.copy}</small> : <small className="field__hint">광고 문구만 입력해 주세요.</small>}
      <small className="field__hint check-form__counter">{value.copy.length}자</small>
    </div>
    <div className="field">
      <span className="check-form__label">첨부파일<small>선택</small></span>
      <div className="check-form__upload">
        <label className="button button--secondary check-form__file-button"><Icon name="clip" size={16} />파일 첨부<input type="file" multiple accept=".pdf,.docx,.xlsx" onChange={updateFiles} aria-label="첨부 파일" aria-describedby="check-attachments-hint" /></label>
        <small id="check-attachments-hint" className="field__hint">.pdf · .xlsx · .docx · 여러 개 가능 · 합계 10MB까지</small>
      </div>
      {fileError ? <small className="field__error" role="alert">{fileError}</small> : null}
      {files.length > 0 ? <>
        <ul className="attachment-list">{files.map((file) => <li key={`${file.name}-${file.lastModified}`}><span className="attachment-list__name"><Icon name="file" size={16} />{file.name}</span><span className="attachment-list__size">{formatBytes(file.size)}</span><button type="button" className="attachment-list__remove" onClick={() => removeFile(file)} aria-label={`${file.name} 삭제`}>×</button></li>)}</ul>
        <small className="check-form__total">{files.length}개 파일 · {formatBytes(totalBytes)} / 10MB</small>
      </> : null}
    </div>
    <div className="check-form__selects">
      <div className="field"><label htmlFor="check-productType">식품 분류<b className="required-mark" aria-hidden="true">*</b></label><SelectMenu variant="field" id="check-productType" label="식품 분류" placeholder="식품 분류를 선택해 주세요" value={value.productType} onChange={(next) => onChange("productType", next)} required invalid={Boolean(errors.productType)} describedBy={errors.productType ? "check-productType-error" : undefined} options={[{ value: "health-functional-food", label: "건강기능식품" }, { value: "general-food", label: "일반식품" }, { value: "children-preferred-food", label: "어린이기호식품" }]} />{fieldError("productType")}</div>
      <div className="field"><label htmlFor="check-channel">게시 채널<b className="required-mark" aria-hidden="true">*</b></label><SelectMenu variant="field" id="check-channel" label="게시 채널" placeholder="게시 채널을 선택해 주세요" value={value.channel} onChange={(next) => onChange("channel", next)} required invalid={Boolean(errors.channel)} describedBy={errors.channel ? "check-channel-error" : undefined} options={[{ value: "상세페이지", label: "상세페이지" }, { value: "SNS", label: "SNS" }, { value: "배너", label: "배너" }]} />{fieldError("channel")}</div>
    </div>
    <details className="check-form__details"><summary>추가 정보 (선택)</summary><div className="field"><label htmlFor="check-ingredient">원재료</label><input id="check-ingredient" value={value.ingredient} onChange={update("ingredient")} placeholder="예: 대두(국산), 응고제" aria-invalid={Boolean(errors.ingredient)} aria-describedby={errors.ingredient ? "check-ingredient-error" : "check-ingredient-hint"} />{errors.ingredient ? fieldError("ingredient") : <small id="check-ingredient-hint" className="field__hint">제품에 표시된 원재료를 첨가물과 원산지까지 모두 적어 주세요.</small>}</div><div className="field"><label htmlFor="check-netWeight">내용량</label><input id="check-netWeight" value={value.netWeight ?? ""} onChange={update("netWeight")} maxLength={PRODUCT_FACT_MAX} placeholder="예: 400g" /></div><div className="field"><label htmlFor="check-shelfLife">소비기한</label><input id="check-shelfLife" value={value.shelfLife ?? ""} onChange={update("shelfLife")} maxLength={PRODUCT_FACT_MAX} placeholder="예: 제조일로부터 6개월" /></div>{value.productType === "health-functional-food" ? <div className="field"><label htmlFor="check-recognitionNo">기능성원료 인정번호</label><input id="check-recognitionNo" value={value.recognitionNo ?? ""} onChange={update("recognitionNo")} placeholder="예: 제2023-40호" /></div> : null}</details>
    <div className="note"><Icon name="info" size={16} /><span>[심의 요청]을 누르면 AI가 1차 검토 보고서를 작성하고 결과를 검토함에 자동 저장합니다.</span></div>
    <div className="actions">{onCancel ? <Button type="button" variant="secondary" onClick={onCancel}>취소</Button> : null}<Button type="submit" disabled={pending}>{pending ? <><span className="button__spinner" aria-hidden="true" />심의 중</> : "심의 요청"}</Button></div>
  </form>;
}

function formatBytes(bytes: number) {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)}MB`;
  return `${Math.max(1, Math.round(bytes / 1024))}KB`;
}
