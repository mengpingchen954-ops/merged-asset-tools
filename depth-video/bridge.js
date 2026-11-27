const localOrigin = "http://127.0.0.1:18757";
const frame = document.querySelector("#depth-workbench");
const connect = document.querySelector("#connect");
const status = document.querySelector("#connection-status");
const retry = document.querySelector("#retry");
let timeout;

window.addEventListener("message", (event) => {
  if (event.origin !== localOrigin || event.source !== frame.contentWindow || event.data?.type !== "depth-video-ready") return;
  clearTimeout(timeout);
  connect.hidden = true;
  frame.hidden = false;
  retry.disabled = false;
});

function tryConnect() {
  clearTimeout(timeout);
  retry.disabled = true;
  status.textContent = "正在连接本机工作台…";
  frame.src = localOrigin + "/toolbox?connect=" + Date.now();
  timeout = setTimeout(() => {
    status.textContent = "尚未连接。请先启动本机工作台，再点重新连接。";
    retry.disabled = false;
  }, 7000);
}

retry.addEventListener("click", tryConnect);
tryConnect();
