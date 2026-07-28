// Episode card artwork fallback (28 Jul 2026).
//
// A card whose image comes from YouTube's CDN can fail for two distinct
// reasons, both confirmed real on this site's own episodes:
//   1. maxresdefault.jpg isn't generated for every video (only high-enough
//      resolution uploads get it) -- mqdefault.jpg always is, for any video
//      that exists, and is true 16:9 rather than 4:3 letterboxed.
//   2. The video itself isn't publicly reachable (private, deleted, or
//      restricted). Then EVERY thumbnail size 404s and there is nothing on
//      YouTube's CDN to fall back to at all.
//
// So this walks maxres -> mq -> the stock SVG, and drops the has-photo class
// on the way out so the SVG gets its original centred-glyph sizing back
// instead of being stretched to cover the card.
document.querySelectorAll("img[data-fallback]").forEach((img) => {
  const chain = img.dataset.fallback.split("|").filter(Boolean);
  img.addEventListener("error", () => {
    const next = chain.shift();
    if (next) {
      img.src = next;
      return;
    }
    img.src = "/static/img/card-stickman.svg";
    if (img.parentNode) img.parentNode.classList.remove("has-photo");
  });
});

const button = document.querySelector(".nav-toggle");
const nav = document.querySelector("#primary-nav");

if (button && nav) {
  button.addEventListener("click", () => {
    const open = nav.classList.toggle("open");
    button.setAttribute("aria-expanded", String(open));
  });
}
