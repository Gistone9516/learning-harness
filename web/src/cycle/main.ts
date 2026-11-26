// 사이클 화면 진입점. cycle.html이 불러온다. 기존 v5 진입점(src/main.ts)과 따로 둔다.
import "../styles/tokens.css";
import "./cycle.css";
import { startApp } from "./app";

const root = document.getElementById("app");
if (root) startApp(root);
