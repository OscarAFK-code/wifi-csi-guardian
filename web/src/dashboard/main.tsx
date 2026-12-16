import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../shared/theme.css";
import "./dashboard.css";
import { App } from "./App";

if (new URLSearchParams(location.search).has("noanim")) document.documentElement.classList.add("noanim");   // 截圖用
createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
