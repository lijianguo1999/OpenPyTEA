import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";

const query = new URLSearchParams(location.search);
const root = createRoot(document.getElementById("root")!);
const screen = query.has("regional")
  ? import("./regional/RegionalPage")
  : query.has("analysis") || query.has("batch")
    ? import("./batch/Dashboard")
    : import("./App");
screen
  .then(({ default: Page }) =>
    root.render(
      <StrictMode>
        <Page />
      </StrictMode>,
    ),
  )
  .catch(() => root.render(<p role="alert">页面加载失败，请刷新页面。</p>));
