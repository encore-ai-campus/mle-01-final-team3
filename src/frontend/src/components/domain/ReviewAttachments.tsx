import { getApiBaseUrl } from "../../api/apiConfig";
import type { ReviewDetail } from "../../types/domain";
import { Card } from "../ui/Card";

export function ReviewAttachments({ detail }: { detail: ReviewDetail }) {
  const baseUrl = getApiBaseUrl();
  return <Card>
    <h2>첨부 파일</h2>
    {detail.attachments.length === 0 ? <p>첨부파일이 없습니다.</p> : <ul>
      {detail.attachmentFiles?.length ? detail.attachmentFiles.map((file) => <li key={file.id}>
        {baseUrl ? <a href={`${baseUrl}/attachments/${encodeURIComponent(file.id)}`}>{file.name}</a> : file.name}
      </li>) : detail.attachments.map((name) => <li key={name}>{name}</li>)}
    </ul>}
  </Card>;
}
