/** Keep the browser's or phone's own bar in the page colour of the chosen theme.
 *  An installed app has no address bar, so the bar sits right on the page (#2950). */
export function followThemeColor() {
  const root = document.documentElement;
  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  if (!meta) return;
  const update = () => {
    const color = getComputedStyle(root).getPropertyValue('--bg').trim();
    if (color) meta.content = color;
  };
  update();
  new MutationObserver(update).observe(root, { attributeFilter: ['data-theme'] });
}
