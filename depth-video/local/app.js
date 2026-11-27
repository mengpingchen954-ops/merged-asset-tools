const get = (id) => document.getElementById(id);
const file = get('file'), source = get('source'), result = get('result');
const convert = get('convert'), replace = get('replace'), crop = get('crop');
const progress = get('progress'), status = get('status'), drop = get('drop-zone');
const example = get('example'), download = get('download-link');
const invert = get('invert'), audio = get('audio'), preview = get('preview');
const pickers = document.querySelectorAll('.pick');
const supported = /\.(mp4|mov|m4v|webm|mkv|avi)$/i;
let chosen, localURL, busy = false;

if (location.pathname === '/toolbox' && window.parent !== window) {
  window.parent.postMessage({type: 'depth-video-ready'}, 'https://mengpingchen954-ops.github.io');
}

function message(text, error = false) {
  if (status.textContent !== text) status.textContent = text;
  status.classList.toggle('error', error);
}

function setBusy(on) {
  busy = on;
  [file, convert, crop, invert, audio, preview, example, ...pickers].forEach(el => { el.disabled = on; });
  convert.disabled = on || !chosen;
}

function clearResult() {
  result.hidden = true;
  result.removeAttribute('src');
  result.load();
  get('result-empty').hidden = false;
  get('result-note').textContent = '灰度深度图 · MP4';
  get('result-tag').textContent = '输出';
  download.hidden = true;
}

function showVideo(url, filename) {
  result.src = url;
  result.hidden = false;
  get('result-empty').hidden = true;
  get('result-note').textContent = filename;
  get('result-tag').textContent = '可预览';
  download.href = url + '?download';
  download.download = filename;
  download.hidden = false;
}

function choose(video) {
  if (busy || !video) return;
  if (!supported.test(video.name) || !video.size || video.size > 1024 ** 3) {
    message('请选择不超过 1 GB 的 MP4、MOV、M4V、WebM、MKV 或 AVI。', true);
    return;
  }
  chosen = video;
  if (localURL) URL.revokeObjectURL(localURL);
  localURL = URL.createObjectURL(video);
  source.src = localURL;
  source.hidden = false;
  get('input-empty').hidden = true;
  get('source-note').textContent = video.name;
  replace.hidden = false;
  clearResult();
  progress.hidden = true;
  message('视频已选好。');
  setBusy(false);
}

pickers.forEach(button => button.addEventListener('click', () => file.click()));
file.addEventListener('change', () => { choose(file.files[0]); file.value = ''; });
source.addEventListener('error', () => {
  if (chosen && !busy && source.currentSrc === localURL) {
    message('浏览器无法预览这种格式，仍可尝试转换。');
  }
});
drop.addEventListener('dragover', event => {
  event.preventDefault();
  event.dataTransfer.dropEffect = busy ? 'none' : 'copy';
  if (!busy) drop.classList.add('dragging');
});
drop.addEventListener('dragleave', event => { if (!drop.contains(event.relatedTarget)) drop.classList.remove('dragging'); });
drop.addEventListener('drop', event => {
  event.preventDefault();
  drop.classList.remove('dragging');
  choose(event.dataTransfer.files[0]);
});
window.addEventListener('dragover', event => { if (event.dataTransfer.types.includes('Files')) event.preventDefault(); });
window.addEventListener('drop', event => { if (event.dataTransfer.types.includes('Files')) event.preventDefault(); });

function submit(query) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open('POST', '/api/jobs?' + query);
    request.responseType = 'json';
    request.upload.onprogress = ({lengthComputable, loaded, total}) => {
      if (lengthComputable) progress.value = Math.floor(100 * loaded / total);
    };
    request.onload = () => {
      if (request.status === 202) resolve(request.response.id);
      else reject(new Error(request.response?.error || '无法开始转换，请重试。'));
    };
    request.onerror = () => reject(new Error('无法连接本机工作台，请重新启动后重试。'));
    request.send(chosen);
  });
}

convert.addEventListener('click', async () => {
  if (!chosen || busy) return;
  setBusy(true);
  clearResult();
  const short = preview.checked;
  const query = new URLSearchParams({name: chosen.name, crop: Number(crop.checked), invert: Number(invert.checked),
    audio: Number(audio.checked), preview: Number(short)});
  progress.hidden = false;
  progress.value = 0;
  message('正在读取视频…');
  try {
    const id = await submit(query);
    const url = '/api/jobs/' + id;
    progress.removeAttribute('value');
    message('正在加载深度模型…');
    for (;;) {
      const response = await fetch(url);
      const job = await response.json();
      if (!response.ok || job.stage === 'error') throw new Error(job.error || '转换失败，请重试。');
      if (job.stage === 'done') {
        showVideo(url + '/video', job.filename);
        progress.value = 100;
        message(short ? '预览已生成，可以播放或下载。' : '转换完成，可以播放或下载。');
        break;
      }
      if (job.stage === 'analyzing') message('正在识别镜头和录屏边栏…');
      if (job.stage === 'calibrated') message('已套用这段样片的边栏和镜头设置…');
      if (job.stage === 'running') {
        const percent = Math.min(99, Math.floor(100 * job.frames / Math.max(1, job.total)));
        progress.value = percent;
        message('正在生成深度图 · ' + percent + '%');
      }
      await new Promise(resolve => setTimeout(resolve, 750));
    }
  } catch (error) {
    progress.hidden = true;
    message(error.message, true);
  } finally {
    setBusy(false);
  }
});

fetch('/example.mp4', {method: 'HEAD'}).then(response => { example.hidden = !response.ok; }).catch(() => {});
example.addEventListener('click', () => {
  showVideo('/example.mp4', '下载_深度视频_新版.mp4');
  message('已载入新版工作台生成的完整样片。');
});
