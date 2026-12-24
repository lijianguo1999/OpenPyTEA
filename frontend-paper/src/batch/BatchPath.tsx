import { useLocale } from "../i18n";
import { paperUrl, setupUrl, sourceVersion } from "./workflow";
import "./workflow.css";

export default function BatchPath({ paper, years, step }: {
  paper: string;
  years: number[];
  step: "setup" | "progress" | "results";
}) {
  const en = useLocale().locale === "en";
  const current = {
    setup: en ? "Settings" : "设置",
    progress: en ? "Progress" : "计算进度",
    results: en ? "LCOP results" : "LCOP 结果",
  };
  const title = en ? "Automatic regional analysis" : "自动区域分析";
  return (
    <nav className="lcop-path" aria-label={en ? "Breadcrumb" : "页面路径"}>
      <i className="breadcrumb-mark" aria-hidden="true" />
      <a href="?paperAnalysis=1">{en ? "Project" : "项目"}</a>
      <span aria-hidden="true">›</span>
      <a href={paperUrl(paper)}>{en ? "Paper analysis" : "论文分析"}</a>
      {sourceVersion(paper) && <>
        <span aria-hidden="true">›</span>
        {step === "setup" ? <span>{title}</span> : <a href={setupUrl(paper, years)}>{title}</a>}
      </>}
      <span aria-hidden="true">›</span>
      <strong aria-current="page">{current[step]}</strong>
    </nav>
  );
}
