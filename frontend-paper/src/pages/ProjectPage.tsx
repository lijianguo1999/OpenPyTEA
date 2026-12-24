import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  setProjectMeta, addPlant, activatePlant, duplicatePlant, renamePlant,
  deletePlant, setPlantPfd,
} from "../api/client";
import type { ProjectMeta, ProjectOverview } from "../types";
import HelpTip from "../components/HelpTip";
import PfdWindow from "../components/PfdWindow";
import { tr, useLocale } from "../i18n";

interface Props {
  project: ProjectOverview | null;
  /** New overview after an action; `switched` = the open plant changed. */
  onProjectChange: (o: ProjectOverview, switched: boolean) => void;
  onOpenPlant: () => void;
  onPaper: () => void;
  setError: (e: string | null) => void;
  markDirty: () => void;
}

const fmt = (n: number | null | undefined) =>
  n != null ? n.toLocaleString("en-US", { maximumFractionDigits: 2 }) : "–";

const fmtCompact = (n: number | null | undefined) => {
  if (n == null) return "–";
  const abs = Math.abs(n);
  if (abs >= 1e9) return (n / 1e9).toFixed(2) + "B";
  if (abs >= 1e6) return (n / 1e6).toFixed(2) + "M";
  if (abs >= 1e3) return (n / 1e3).toFixed(2) + "k";
  return n.toFixed(2);
};

const pct = (n: number | null | undefined) => (n != null ? (n * 100).toFixed(2) + "%" : "–");

/** Native confirm in Tauri (window.confirm is suppressed in its webview). */
async function askConfirm(message: string, title: string): Promise<boolean> {
  try {
    const { isTauri } = await import("@tauri-apps/api/core");
    if (isTauri()) {
      const { ask } = await import("@tauri-apps/plugin-dialog");
      return await ask(message, { title, okLabel: "Delete", cancelLabel: "Cancel", kind: "warning" });
    }
  } catch {
    // fall through to the browser dialog
  }
  return window.confirm(message);
}

export default function ProjectPage({
  project, onProjectChange, onOpenPlant, setError, markDirty, onPaper,
}: Props) {
  const { locale } = useLocale();
  const l = (zh: string, en: string) => tr(locale, zh, en);
  const [meta, setMeta] = useState<ProjectMeta | null>(project?.meta ?? null);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [busy, setBusy] = useState(false);

  // The description box grows with its text (CSS field-sizing isn't in
  // the macOS webview), never below its 3 rows
  const descRef = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = descRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`;
  }, [meta?.description]);

  // The form is local while editing — re-syncing on every overview would
  // clobber a field being typed in while another field's save returns. The
  // parent remounts this page (new key) when a different project loads.
  useEffect(() => {
    if (project && !meta) setMeta(project.meta);
  }, [project, meta]);

  const entry = (
    <div className="project-plants-header paper-entry">
      <div>
        <h2>{l("论文分析", "Paper analysis")}</h2>
        <p className="project-hint">{l("提取完整技术路线、记录假设，并结合本地经济情景比较区域 LCOP。", "Extract complete technology routes, document assumptions, and compare regional LCOP with the local economic scenarios.")}</p>
      </div>
      <div className="paper-actions">
        <button className="btn-primary paper-entry-action" onClick={onPaper}>
          <span className="paper-entry-icon" aria-hidden="true">↗</span>
          <span><strong>{l("开始论文分析", "Start paper analysis")}</strong><small>{l("提取技术路线并计算地区 LCOP", "Extract routes and calculate regional LCOP")}</small></span>
        </button>
      </div>
    </div>
  );
  if (!project || !meta) return <div className="project-page">
    <div className="card">{entry}</div>
    <p className="project-hint">{l("正在等待项目服务。可使用本地论文草稿。", "Waiting for the project service. Local paper drafts are available.")}</p>
  </div>;

  const run = async (action: () => Promise<ProjectOverview>, opts: { switched?: boolean; dirty?: boolean } = {}) => {
    setBusy(true);
    setError(null);
    try {
      const o = await action();
      onProjectChange(o, opts.switched ?? false);
      if (opts.dirty ?? true) markDirty();
      return o;
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Project action failed");
      return null;
    } finally {
      setBusy(false);
    }
  };

  const saveMeta = () => {
    const p = project.meta;
    if (meta.name === p.name && meta.description === p.description && meta.user === p.user) return;
    run(() => setProjectMeta(meta));
  };

  const commitRename = async (id: string) => {
    if (renamingId !== id) return; // Enter already committed; this is the blur
    const name = renameValue.trim();
    setRenamingId(null);
    const current = project.plants.find((p) => p.id === id)?.name;
    if (!name || name === current) return;
    await run(() => renamePlant(id, name), { switched: id === project.active_plant_id });
  };

  const handleDelete = async (id: string, name: string) => {
    if (!(await askConfirm(`Delete plant "${name}" from the project? This can't be undone.`, "Delete Plant"))) return;
    await run(() => deletePlant(id), { switched: id === project.active_plant_id });
  };

  const handleOpen = async (id: string) => {
    const o = id === project.active_plant_id
      ? project
      : await run(() => activatePlant(id), { switched: true, dirty: false });
    if (o) onOpenPlant();
  };

  // Double-clicking a row (not its buttons or rename box) opens the plant
  // here; the process flow diagram window shows the open plant
  const showPfd = (e: React.MouseEvent, id: string) => {
    if ((e.target as HTMLElement).closest("button, input") || id === project.active_plant_id) return;
    run(() => activatePlant(id), { switched: true, dirty: false });
  };
  const pfdPlant = project.plants.find((p) => p.id === project.active_plant_id);

  return (
    <div className="project-page">
      <div className="card">
        <h2>{l("项目详情", "Project Details")}</h2>
        <div className="form-grid">
          <div className="form-group">
            <label>{l("项目名称", "Project Name")}<HelpTip id="project.name" /></label>
            <input
              value={meta.name}
              placeholder={l("未命名项目", "Untitled project")}
              onChange={(e) => setMeta({ ...meta, name: e.target.value })}
              onBlur={saveMeta}
            />
          </div>
          <div className="form-group">
            <label>{l("用户名", "User Name")}<HelpTip id="project.user" /></label>
            <input
              value={meta.user}
              onChange={(e) => setMeta({ ...meta, user: e.target.value })}
              onBlur={saveMeta}
            />
          </div>
          <div className="form-group">
            <label>{l("创建日期", "Date Created")}<HelpTip id="project.created" /></label>
            <input value={meta.created} readOnly disabled />
          </div>
        </div>
        <div className="form-group" style={{ marginTop: 12 }}>
          <label>{l("项目说明", "Project Description")}<HelpTip id="project.description" /></label>
          <textarea
            ref={descRef}
            rows={3}
            style={{ resize: "vertical", overflow: "hidden" }}
            value={meta.description}
            placeholder={l("范围、假设、数据来源…", "Scope, assumptions, data sources…")}
            onChange={(e) => setMeta({ ...meta, description: e.target.value })}
            onBlur={saveMeta}
          />
        </div>
      </div>

      <div className="card">
        {entry}
      </div>

      <div className="card">
        <div className="project-plants-header">
          <h2>{l("工厂", "Plants")}<HelpTip id="project.plants" /></h2>
          <div className="project-plants-actions">
            <button className="btn-primary" disabled={busy} onClick={() => run(() => addPlant(), { switched: true })}>
              {l("+ 添加工厂", "+ Add Plant")}
            </button>
          </div>
        </div>
        <p className="project-hint">
          {l("工厂配置、设备、结果、分析和蒙特卡洛页面均针对当前工厂（●）操作。示例会作为新项目打开完整案例，并附带已运行的分析。双击工厂可将其打开，并在下方显示流程图。", "Plant Config, Equipment, Results, Analysis and Monte Carlo work on the open plant (●). An example opens a whole case study as a new project, with its analyses already run. Double-click a plant to open it and show its process flow diagram below.")}
        </p>
        <div style={{ overflowX: "auto" }}>
          <table>
            <thead>
              <tr>
                <th style={{ width: 24 }}></th>
                <th>{l("工厂", "Plant")}</th><th>{l("币种", "Currency")}</th><th>{l("设备", "Equipment")}</th>
                <th>LCOP</th><th>NPV</th><th>IRR</th><th>{l("回收期（年）", "Payback (yr)")}</th><th></th>
              </tr>
            </thead>
            <tbody>
              {project.plants.map((p) => {
                const active = p.id === project.active_plant_id;
                return (
                  <tr key={p.id} className={active ? "project-row-active" : undefined} onDoubleClick={(e) => showPfd(e, p.id)} title="Double-click to open this plant">
                    <td className="project-dot" title={active ? "Open plant" : undefined}>{active ? "●" : "○"}</td>
                    <td>
                      {renamingId === p.id ? (
                        <input
                          className="project-rename"
                          autoFocus
                          value={renameValue}
                          onChange={(e) => setRenameValue(e.target.value)}
                          onBlur={() => commitRename(p.id)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") commitRename(p.id);
                            else if (e.key === "Escape") setRenamingId(null);
                          }}
                        />
                      ) : (
                        <span className="project-plant-name">{p.name}</span>
                      )}
                    </td>
                    <td>{p.currency}</td>
                    <td className="number">{p.equipment_count}</td>
                    <td className="number">{fmt(p.metrics?.levelized_cost)}</td>
                    <td className="number">{fmtCompact(p.metrics?.npv)}</td>
                    <td className="number">{pct(p.metrics?.irr)}</td>
                    <td className="number">{fmt(p.metrics?.payback_time)}</td>
                    <td className="project-row-actions">
                      <button className="btn-primary btn-small" disabled={busy} onClick={() => handleOpen(p.id)}>
                        {l("打开", "Open")}
                      </button>
                      <button
                        className="btn-secondary btn-small"
                        disabled={busy}
                        onClick={() => { setRenamingId(p.id); setRenameValue(p.name); }}
                      >
                        {l("重命名", "Rename")}
                      </button>
                      <button
                        className="btn-secondary btn-small"
                        disabled={busy}
                        onClick={() => run(() => duplicatePlant(p.id), { switched: true })}
                      >
                        {l("复制", "Duplicate")}
                      </button>
                      <button
                        className="btn-danger"
                        disabled={busy || project.plants.length <= 1}
                        title={project.plants.length <= 1 ? l("项目至少需要一个工厂", "A project needs at least one plant") : undefined}
                        onClick={() => handleDelete(p.id, p.name)}
                      >
                        {l("删除", "Delete")}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {pfdPlant && (
        <div className="card">
          <h2>{l("工艺流程图", "Process Flow Diagram")}<HelpTip id="project.pfd" /></h2>
          <PfdWindow
            key={pfdPlant.id}
            title={pfdPlant.name}
            image={pfdPlant.pfd}
            busy={busy}
            onChange={(image) => run(() => setPlantPfd(pfdPlant.id, image))}
          />
        </div>
      )}
    </div>
  );
}
