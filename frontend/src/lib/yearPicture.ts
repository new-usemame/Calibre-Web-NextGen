import { resourceUrl } from './api';
import type { YearBook } from './readingYear';

const WIDTH = 1080;
const HEIGHT = 1350;
const MARGIN = 64;
const TOP = 250;
const BOTTOM = 96;
const WIDEST_COVER = 420;

/** The largest 2:3 covers of which `count` fit, and how many go on a row. */
function layout(count: number, width: number, height: number, gap: number) {
  let best = { columns: 1, cover: 0 };
  for (let columns = 1; columns <= count; columns += 1) {
    const rows = Math.ceil(count / columns);
    const cover = Math.min(WIDEST_COVER, (width - (columns - 1) * gap) / columns, ((height - (rows - 1) * gap) / rows) * (2 / 3));
    if (cover > best.cover) best = { columns, cover };
  }
  return best;
}

async function load(url: string | null): Promise<HTMLImageElement | null> {
  if (!url) return null;
  const image = new Image();
  image.src = resourceUrl(url);
  try {
    await image.decode();
    return image;
  } catch {
    return null;
  }
}

function lines(ctx: CanvasRenderingContext2D, text: string, width: number, most: number) {
  const out: string[] = [];
  for (const word of text.split(/\s+/)) {
    const joined = out.length ? `${out[out.length - 1]} ${word}` : word;
    if (out.length && ctx.measureText(joined).width <= width) out[out.length - 1] = joined;
    else out.push(word);
  }
  return out.slice(0, most);
}

/** One picture of a year's covers in the colours of the reader's theme, to send to friends. */
export async function drawYear(books: YearBook[], heading: string, line: string): Promise<Blob> {
  const canvas = document.createElement('canvas');
  canvas.width = WIDTH;
  canvas.height = HEIGHT;
  const ctx = canvas.getContext('2d')!;
  const theme = getComputedStyle(document.documentElement);
  const color = (name: string) => theme.getPropertyValue(name).trim();
  const font = theme.getPropertyValue('--font-display').trim() || 'system-ui, sans-serif';

  const back = ctx.createLinearGradient(0, 0, 0, HEIGHT);
  back.addColorStop(0, color('--bg-glow'));
  back.addColorStop(1, color('--bg'));
  ctx.fillStyle = back;
  ctx.fillRect(0, 0, WIDTH, HEIGHT);

  const write = (text: string, y: number, size: number, weight: number, ink: string) => {
    ctx.fillStyle = color(ink);
    for (let px = size; px > 16; px -= 2) {
      ctx.font = `${weight} ${px}px ${font}`;
      if (ctx.measureText(text).width <= WIDTH - 2 * MARGIN) break;
    }
    ctx.fillText(text, WIDTH / 2, y);
  };
  ctx.textAlign = 'center';
  write(heading, 124, 72, 700, '--text');
  write(line, 188, 38, 500, '--accent-text');
  write('Calibre-Web NextGen', HEIGHT - 38, 24, 400, '--text-muted');

  const width = WIDTH - 2 * MARGIN;
  const height = HEIGHT - TOP - BOTTOM;
  const gap = books.length > 60 ? 8 : books.length > 24 ? 14 : 22;
  const { columns, cover } = layout(books.length, width, height, gap);
  const tall = cover * 1.5;
  const rows = Math.ceil(books.length / columns);
  const startY = TOP + (height - rows * tall - (rows - 1) * gap) / 2;
  // Covers up to 210 pixels wide are sharp enough from the small ones.
  const images = await Promise.all(books.map((book) => load(cover > 210 ? book.large_cover_url : book.cover_url)));

  images.forEach((image, index) => {
    const row = Math.floor(index / columns);
    const inRow = row === rows - 1 ? books.length - row * columns : columns;
    const x = (WIDTH - inRow * cover - (inRow - 1) * gap) / 2 + (index % columns) * (cover + gap);
    const y = startY + row * (tall + gap);
    ctx.save();
    ctx.beginPath();
    ctx.roundRect(x, y, cover, tall, Math.min(12, cover / 18));
    ctx.clip();
    ctx.fillStyle = color('--surface-2');
    ctx.fillRect(x, y, cover, tall);
    if (image) {
      const scale = Math.max(cover / image.naturalWidth, tall / image.naturalHeight);
      const [w, h] = [image.naturalWidth * scale, image.naturalHeight * scale];
      ctx.drawImage(image, x + (cover - w) / 2, y + (tall - h) / 2, w, h);
    } else {
      const size = Math.max(10, cover / 9);
      ctx.fillStyle = color('--text');
      ctx.font = `600 ${size}px ${font}`;
      lines(ctx, books[index].title, cover * 0.84, 6).forEach((words, at) => {
        ctx.fillText(words, x + cover / 2, y + tall * 0.3 + at * size * 1.25, cover * 0.9);
      });
    }
    ctx.restore();
  });
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error('no picture'))), 'image/jpeg', 0.9);
  });
}
