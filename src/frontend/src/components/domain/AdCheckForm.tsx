import { useState, type ChangeEvent, type FormEvent } from "react";
import type { CheckInput } from "../../types/domain";
import { Button } from "../ui/Button";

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

  return <form className="check-form" onSubmit={onSubmit} noValidate>
    {errorMessages.length > 0 ? <div className="inline-error" role="alert"><ul>{errorMessages.map((message) => <li key={message}>{message}</li>)}</ul></div> : null}
    <p className="check-form__required"><span>*</span> 표시는 필수 입력 항목입니다.</p>
    <label className="field">
      <span>제품명 <b className="required-mark">*</b></span>
      <input value={value.title} onChange={update("title")} placeholder="예: 저당 에너지바" aria-invalid={Boolean(errors.title)} aria-describedby={errors.title ? "check-title-error" : undefined} />
      {errors.title ? <small id="check-title-error" className="field__error">{errors.title}</small> : null}
    </label>
    <label className="field">
      <span>광고 문구 <b className="required-mark">*</b></span>
      <textarea value={value.copy} onChange={update("copy")} rows={7} maxLength={2000} placeholder="검토할 광고 문구를 입력해 주세요." aria-invalid={Boolean(errors.copy)} aria-describedby={errors.copy ? "check-copy-error" : undefined} />
      <small className="field__hint check-form__counter">{value.copy.length}자</small>
      {errors.copy ? <small id="check-copy-error" className="field__error">{errors.copy}</small> : null}
    </label>
    <div className="field">
      <span>첨부파일 <small>선택</small></span>
      <label className="check-form__file-button">파일 첨부<input type="file" multiple accept=".pdf,.docx,.xlsx" onChange={updateFiles} aria-label="첨부 파일" aria-describedby="check-attachments-hint" /></label>
      <small id="check-attachments-hint" className="field__hint">.pdf · .xlsx · .docx · 여러 개 가능 · 합계 10MB까지</small>
      {fileError ? <small className="field__error" role="alert">{fileError}</small> : null}
      {files.length > 0 ? <ul className="attachment-list">{files.map((file) => <li key={`${file.name}-${file.lastModified}`}><span>{file.name}</span><button type="button" className="button button--ghost button--compact" onClick={() => removeFile(file)} aria-label={`${file.name} 삭제`}>삭제</button></li>)}</ul> : null}
    </div>
    <div className="check-form__selects">
      <label className="field"><span>식품 분류 <b className="required-mark">*</b></span><select value={value.productType} onChange={update("productType")} aria-invalid={Boolean(errors.productType)}><option value="">식품 분류를 선택해 주세요</option><option value="general-food">일반식품</option><option value="health-functional-food">건강기능식품</option><option value="children-preferred-food">어린이 기호식품</option></select></label>
      <label className="field"><span>게시 채널 <b className="required-mark">*</b></span><select value={value.channel} onChange={update("channel")} aria-invalid={Boolean(errors.channel)}><option value="">게시 채널을 선택해 주세요</option><option value="상세페이지">상세페이지</option><option value="SNS">SNS</option><option value="배너">배너</option></select></label>
    </div>
    <details className="check-form__details"><summary>추가 정보 (선택)</summary><label className="field"><span>주요 원료</span><input value={value.ingredient} onChange={update("ingredient")} placeholder="원료명을 쉼표로 구분해 입력하세요" /></label>{value.productType === "health-functional-food" ? <label className="field"><span>기능성원료 인정번호</span><input value={value.recognitionNo ?? ""} onChange={update("recognitionNo")} placeholder="예: 제2023-40호" /></label> : null}</details>
    <p className="check-form__info">ⓘ [심의 요청]을 누르면 AI가 1차 검토 보고서를 작성하고 결과를 검토함에 저장합니다.</p>
    <div className="check-form__actions">{onCancel ? <Button type="button" variant="secondary" onClick={onCancel}>취소</Button> : null}<Button type="submit" disabled={pending}>{pending ? "심의 요청 중…" : "심의 요청"}</Button></div>
  </form>;
}
