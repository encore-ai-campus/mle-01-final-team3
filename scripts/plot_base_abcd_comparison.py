import json, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
for f in ("Malgun Gothic","NanumGothic","AppleGothic"):
    if any(f in x.name for x in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"]=f; break
plt.rcParams["axes.unicode_minus"]=False
R="data/data_evaluation/cot_react/judge_cp07_val64/base_abcd_20261207/results/1207-base-abcd-qwen25-base-ABCD/"
M={c:json.load(open(R+c+"/metrics.json",encoding="utf-8")) for c in "ABCD"}
cols={"A":"#257de0","B":"#f47230","C":"#00b894","D":"#f2a600"}
names={"A":"A 기준선","B":"B CoT","C":"C 보완검색","D":"D CoT+보완검색"}
panels=[("판정 정확도·Macro F1",[("Accuracy","accuracy"),("Macro F1","macroF1")],"높을수록 좋음"),
        ("오류율",[("적합 오탐률","suitableFalsePositiveRate"),("부적합 놓침률","unsuitableFalseNegativeRate")],"낮을수록 좋음"),
        ("근거·코드",[("대표 코드 정확도","representativeCodeAccuracy"),("법령 근거 부분일치","goldEvidencePartialMatchRate")],"높을수록 좋음")]
fig,axs=plt.subplots(1,3,figsize=(15,5.2),dpi=150)
for ax,(title,ms,sub) in zip(axs,panels):
    w=0.19
    for j,c in enumerate("ABCD"):
        for k,(lab,key) in enumerate(ms):
            v=M[c]["metrics"][key]
            x=k+(j-1.5)*(w+0.02)
            ax.bar(x,v,w,color=cols[c],label=names[c] if k==0 else None)
            ax.text(x,v+0.015,f"{v:.2f}",ha="center",va="bottom",fontsize=8,color="#191919")
    ax.set_xticks(range(len(ms))); ax.set_xticklabels([m[0] for m in ms],fontsize=10)
    ax.set_ylim(0,1.05); ax.set_title(f"{title}\n({sub})",fontsize=11,color="#191919")
    for s in ("top","right"): ax.spines[s].set_visible(False)
    ax.grid(axis="y",color="#efefef"); ax.set_axisbelow(True)
axs[0].legend(frameon=False,fontsize=9,loc="upper left",bbox_to_anchor=(0,-0.1),ncol=4)
fig.suptitle("Qwen2.5-7B Base · 검증 64건 A/B/C/D (고정 스냅샷 Replay, 보완검색 13건)",fontsize=13,color="#191919")
fig.tight_layout(rect=(0,0.02,1,0.95))
fig.savefig("docs/images/base_abcd_val64_comparison_20261207.png")
