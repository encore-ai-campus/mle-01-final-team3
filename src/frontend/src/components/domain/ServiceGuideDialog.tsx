import { useId } from "react";
import { Dialog } from "../ui/Dialog";
import { FLOW_WIDTH, serviceGuides, type GuideArrow, type GuideNodeKind, type GuideRole } from "../../content/serviceGuide";

const LEGEND: { kind: GuideNodeKind; label: string }[] = [
  { kind: "me", label: "내가 할 일" },
  { kind: "ai", label: "AI가 하는 일" },
  { kind: "team", label: "다른 팀이 하는 일" },
];

/** 흐름도 화살표 하나. 시안처럼 화살촉은 선 굵기에 맞춰 그린다 */
function FlowArrow({ arrow, markerId }: { arrow: GuideArrow; markerId: string }) {
  const named = arrow.label !== "";
  return (
    <svg
      className="guide-flow__arrow"
      role={named ? "img" : undefined}
      aria-label={named ? arrow.label : undefined}
      aria-hidden={named ? undefined : true}
      width={arrow.w}
      height={arrow.h}
      viewBox={`0 0 ${arrow.w} ${arrow.h}`}
      preserveAspectRatio="none"
      style={{ left: arrow.x, top: arrow.y }}
    >
      {arrow.head ? <defs><marker id={markerId} orient="auto" markerWidth="5" markerHeight="5" refX="2" refY="2" overflow="visible"><path d="M0 0 L4 2 L0 4 Z" /></marker></defs> : null}
      <path d={arrow.d} markerEnd={arrow.head ? `url(#${markerId})` : undefined} />
    </svg>
  );
}

/** 업무 현황의 [서비스 안내서] 팝업 (시안 MB-40-1, LB-49-1) */
export function ServiceGuideDialog({ role, open, onClose }: { role: GuideRole; open: boolean; onClose: () => void }) {
  const guide = serviceGuides[role];
  const idBase = useId().replace(/:/g, "");

  return (
    <Dialog open={open} onClose={onClose} title={guide.title} description={guide.description} size="guide">
      <div className="guide">
        <section className="guide-card">
          <div className="guide-card__head">
            <h3>{guide.flowTitle}</h3>
            <ul className="guide-legend">
              {LEGEND.map((item) => <li key={item.kind}><span className={`guide-legend__swatch guide-node--${item.kind}`} aria-hidden="true" />{item.label}</li>)}
            </ul>
          </div>
          <div className="guide-flow-scroll">
            <div className="guide-flow" style={{ width: FLOW_WIDTH, height: guide.flowHeight }}>
              {guide.arrows.map((arrow, index) => <FlowArrow key={`a${index}`} arrow={arrow} markerId={`${idBase}-arrow-${index}`} />)}
              {guide.nodes.map((node) => (
                <div key={`${node.actor}-${node.title}`} className={`guide-node guide-node--${node.kind}`} style={{ left: node.x, top: node.y, width: node.w, height: node.h }}>
                  <span>
                    <span className="guide-node__actor">{node.actor}</span>
                    <b className="guide-node__title">{node.title}</b>
                    <span className="guide-node__desc">{node.desc}</span>
                  </span>
                </div>
              ))}
              {guide.decisions.map((item) => <div key={item.text} className="guide-decision" style={{ left: item.x, top: item.y, width: item.w, height: item.h }}>{item.text}</div>)}
              {guide.labels.map((label) => <div key={label.text} className={`guide-flow__label${label.center ? " guide-flow__label--center" : ""}`} style={{ left: label.x, top: label.y, width: label.w }}>{label.text}</div>)}
              {guide.notes.map((note) => <p key={note.strong} className="guide-flow__note" style={{ left: note.x, top: note.y, width: note.w }}><b>{note.strong}</b><br />{note.text}</p>)}
            </div>
          </div>
        </section>

        <div className="guide-two">
          <section className="guide-card">
            <h3>단계별 이용 방법</h3>
            <ol className="guide-steps">
              {guide.steps.map((step, index) => (
                <li key={step.title}>
                  <span className="guide-steps__num" aria-hidden="true">{index + 1}</span>
                  <div>
                    <h4>{step.title}</h4>
                    <p>{step.body}</p>
                    <p className="guide-steps__note">{step.note}</p>
                  </div>
                </li>
              ))}
            </ol>
          </section>
          <section className="guide-card">
            <h3>용어 안내</h3>
            <dl className="guide-terms">
              {guide.terms.map((item) => <div key={item.term}><dt>{item.term}</dt><dd>{item.desc}</dd></div>)}
            </dl>
          </section>
        </div>

        <section className="guide-card">
          <h3>상황별 처리 방법</h3>
          <div className="guide-table-scroll">
            <table className="guide-table">
              <thead><tr><th scope="col">상황</th><th scope="col">처리 방법</th></tr></thead>
              <tbody>{guide.situations.map((row) => <tr key={row.situation}><th scope="row">{row.situation}</th><td>{row.action}</td></tr>)}</tbody>
            </table>
          </div>
        </section>
      </div>
    </Dialog>
  );
}
