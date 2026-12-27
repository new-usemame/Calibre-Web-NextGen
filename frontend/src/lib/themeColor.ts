let own: string | null = null;

function update() {
  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  const color = own ?? getComputedStyle(document.documentElement).getPropertyValue('--bg').trim();
  if (meta && color) meta.content = color;
}

/** A page with a colour of its own, such as an open book: the bars take that until it passes null.
 *  iPhones colour their bars after the body, not after the meta tag. */
export function setPageColor(color: string | null) {
  own = color;
  document.body.style.background = color ?? '';
  update();
}

/** Keep the browser's or phone's own bar in the page colour of the chosen theme.
 *  An installed app has no address bar, so the bar sits right on the page (#2950). */
export function followThemeColor() {
  const root = document.documentElement;
  update();
  new MutationObserver(update).observe(root, { attributeFilter: ['data-theme'] });
}
