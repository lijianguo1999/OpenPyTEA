import { tr, useLocale } from "../i18n";

interface Props {
  onContinue: () => void;
}

export default function WelcomePage({ onContinue }: Props) {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  return (
    <div className="welcome">
      <div className="welcome-card">
        <h1 className="welcome-title">{l("技术经济分析", "Techno-Economic Analysis")}</h1>
        <p className="welcome-subtitle">
          {l("面向化工与能源系统技术经济评估的开源工具包", "Open-source toolkit for techno-economic assessment of chemical and energy systems")}
        </p>

        <div className="welcome-columns">
          <ul className="welcome-features">
            <li>
              <strong>{l("设备成本估算", "Equipment costing")}</strong> — {l("使用内置关联式和 CEPCI 指数估算设备购置及安装成本。", "estimate purchased and installed costs from built-in correlations and CEPCI escalation.")}
            </li>
            <li>
              <strong>{l("工厂经济分析", "Plant economics")}</strong> — {l("汇总 CAPEX/OPEX 并进行折现现金流分析，计算 NPV、IRR、回收期和盈亏平衡价格。", "assemble CAPEX/OPEX and run discounted cash flow with NPV, IRR, payback, and break-even price.")}
            </li>
            <li>
              <strong>{l("敏感性与龙卷风图", "Sensitivity & tornado")}</strong> — {l("逐一改变参数，识别影响最大的因素。", "vary parameters one at a time to see which drivers matter most.")}
            </li>
            <li>
              <strong>{l("蒙特卡洛分析", "Monte Carlo")}</strong> — {l("通过数千次情景抽样和统计图量化不确定性。", "quantify uncertainty across thousands of scenarios with histograms and summary statistics.")}
            </li>
            <li>
              <strong>{l("工厂对比", "Compare plants")}</strong> — {l("并排加载多种配置，评估设计取舍。", "load multiple configurations side-by-side to evaluate design trade-offs.")}
            </li>
          </ul>
        </div>

        <p className="welcome-hint">
          {l("提示：点击顶部的", "Tip: try ")}<em>{l("示例", "Examples")}</em>{l("加载预置案例。", " in the top bar to load a pre-built case study.")}
        </p>

        <button className="btn-primary welcome-cta" onClick={onContinue}>
          {l("开始使用 →", "Get Started →")}
        </button>
      </div>
    </div>
  );
}
