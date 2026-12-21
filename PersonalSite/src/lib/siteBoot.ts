type BootMedia = HTMLImageElement | HTMLVideoElement;

/**
 * 首次布局后只取一次主图。明确指定的封面在屏外时，筛选区本身就是首屏。
 * 不预取懒加载图片，也不在后续布局或轮换时追加等待项。
 */
function firstScreenMedia(main: Element): BootMedia | undefined {
  const marked = main.querySelectorAll<BootMedia>("img[data-boot-first], video[data-boot-first]");
  const candidates = marked.length ? marked : main.querySelectorAll<BootMedia>("img, video");
  for (const media of candidates) {
    const poster = media instanceof HTMLVideoElement && media.poster;
    if (!media.currentSrc && !media.getAttribute("src") && !poster) {
      continue;
    }
    const rect = media.getBoundingClientRect();
    if (
      rect.width <= 0 || rect.height <= 0 ||
      rect.bottom <= 0 || rect.top >= window.innerHeight ||
      rect.right <= 0 || rect.left >= window.innerWidth
    ) {
      continue;
    }
    const style = getComputedStyle(media);
    if (style.visibility === "visible" && style.opacity !== "0") {
      return media;
    }
  }
}

/** 只等已展示的图片。视频封面没有独立的 load 事件，单独解码该封面即可。 */
function waitForCover(media: BootMedia, gate: SiteBootGate) {
  const { signal, ready } = gate;
  let image: HTMLImageElement;
  if (media instanceof HTMLImageElement) {
    image = media;
  } else if (media.poster) {
    image = new Image();
    image.src = media.poster;
  } else {
    // 页面视频默认只预载元数据，不为进站强制播放。
    if (media.readyState >= HTMLMediaElement.HAVE_METADATA || media.error) {
      ready();
      return;
    }
    for (const event of ["loadedmetadata", "error", "abort"]) {
      media.addEventListener(event, ready, { once: true, signal });
    }
    return;
  }

  const decoded = () => {
    if (!signal.aborted) ready();
  };
  const decode = () => {
    if (image.naturalWidth > 0 && typeof image.decode === "function") {
      void image.decode().then(decoded, decoded);
    } else {
      ready();
    }
  };
  if (image.complete) {
    decode();
  } else {
    image.addEventListener("load", decode, { once: true, signal });
    image.addEventListener("error", ready, { once: true, signal });
    image.addEventListener("abort", ready, { once: true, signal });
  }
}

export function releaseSiteBootWhenFirstScreenReady() {
  const gate = window.__siteBoot;
  if (!gate) return;

  let frame = 0;
  const findMain = () => {
    const main = document.querySelector("main");
    if (!main?.firstElementChild) {
      frame = requestAnimationFrame(findMain);
      return;
    }
    frame = requestAnimationFrame(() => {
      const cover = firstScreenMedia(main);
      if (!cover) {
        gate.ready();
        return;
      }
      gate.mark(0.75);
      waitForCover(cover, gate);
    });
  };
  frame = requestAnimationFrame(findMain);
  gate.signal.addEventListener("abort", () => cancelAnimationFrame(frame), { once: true });
}

/** 退出动画结束或达到总时限后，才允许页内轮换开表。 */
export function whenSiteBootReleased(): Promise<void> {
  const gate = window.__siteBoot;
  if (!gate) return Promise.resolve();
  return new Promise((resolve) => {
    gate.signal.addEventListener("abort", () => resolve(), { once: true });
  });
}
