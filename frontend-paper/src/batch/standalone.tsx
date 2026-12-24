import { createRoot } from "react-dom/client";
import { LocaleProvider } from "../i18n";
import Dashboard from "./Dashboard";
import "../index.css";
createRoot(document.getElementById("root")!).render(<LocaleProvider><Dashboard /></LocaleProvider>);
