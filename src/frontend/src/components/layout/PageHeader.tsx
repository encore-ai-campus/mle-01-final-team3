import type { ReactNode } from "react";
import { Icon } from "../ui/Icon";

interface PageHeaderProps {
  /** 예전 영문 소제목. 디자인 시안에는 없어서 화면에 그리지 않는다. */
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: ReactNode;
  /** 제목 위 "‹ 검토함으로" 같은 돌아가기 링크 */
  back?: { label: string; href: string; onClick: () => void };
}

export function PageHeader({ title, description, actions, back }: PageHeaderProps) {
  return (
    <>
      {back ? <a className="page-back" href={back.href} onClick={(event) => { event.preventDefault(); back.onClick(); }}><Icon name="chevronLeft" size={14} />{back.label}</a> : null}
      <header className="page-header">
        <div>
          <h1>{title}</h1>
          {description ? <p className="page-header__description">{description}</p> : null}
        </div>
        {actions ? <div className="page-header__actions">{actions}</div> : null}
      </header>
    </>
  );
}
