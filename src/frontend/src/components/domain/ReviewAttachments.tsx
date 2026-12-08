import { getApiBaseUrl } from "../../api/apiConfig";
import type { ReviewFlowApi } from "../../api/reviewFlowApi";
import type { ReviewDetail } from "../../types/domain";
import { Card } from "../ui/Card";
import { AttachmentDownload } from "./AttachmentDownload";

export function ReviewAttachments({ detail, reviewFlow }: { detail: ReviewDetail; reviewFlow?: ReviewFlowApi }) {
  const baseUrl = getApiBaseUrl();
  return <Card>
    <h2>첨부 파일</h2>
    {detail.attachments.length === 0 ? <p>첨부파일이 없습니다.</p> : <ul>
      {detail.attachmentFiles?.length ? detail.attachmentFiles.map((file) => <li key={file.id}>
        <AttachmentDownload name={file.name} href={baseUrl ? `${baseUrl}/attachments/${encodeURIComponent(file.id)}` : undefined} download={reviewFlow ? () => reviewFlow.downloadAttachment(file.id) : undefined} />
      </li>) : detail.attachments.map((name) => <li key={name}>{name}</li>)}
    </ul>}
  </Card>;
}
