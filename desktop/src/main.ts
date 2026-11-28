import { invoke } from "@tauri-apps/api/core";
import "./style.css";

const status = document.querySelector<HTMLParagraphElement>("#status")!;
const loading = document.querySelector<HTMLDivElement>("#loading")!;
const retry = document.querySelector<HTMLButtonElement>("#retry")!;
const details = document.querySelector<HTMLDetailsElement>("#error-details")!;
const errorMessage = document.querySelector<HTMLPreElement>("#error-message")!;

function showError(error: unknown): void {
  loading.hidden = true;
  retry.hidden = false;
  status.textContent = "配置或本地服务未完成，请检查后重试。";
  errorMessage.textContent = error instanceof Error ? error.message : String(error);
  details.hidden = false;
}

async function start(): Promise<void> {
  retry.hidden = true;
  details.hidden = true;
  loading.hidden = false;
  status.textContent = "正在启动本地服务…";
  try {
    const url = await invoke<string>("start_backend");
    status.textContent = "正在读取连接配置…";
    window.location.replace(url);
  } catch (error) {
    showError(error);
  }
}

retry.addEventListener("click", start);
void start();
