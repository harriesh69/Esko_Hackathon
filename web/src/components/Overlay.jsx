// The artwork image with boxes drawn over it in PDF coordinates, so the boxes stay put at any size.
// `focus` (a box) zooms the view onto that spot; two overlays given the same focus move together.

function zoomFor(focus, page) {
  if (!focus) return { k: 1, transform: "none" };
  const [x0, y0, x1, y1] = focus;
  const bw = Math.max(x1 - x0, 8);
  const bh = Math.max(y1 - y0, 8);
  const k = Math.max(1.8, Math.min(5, page.width / (bw * 2.4), page.height / (bh * 3.2)));
  const cx = (x0 + x1) / 2 / page.width;
  const cy = (y0 + y1) / 2 / page.height;
  const clamp = (v) => Math.max((1 - k) * 100, Math.min(0, v));
  const tx = clamp(50 - cx * 100 * k);
  const ty = clamp(50 - cy * 100 * k);
  return { k, transform: `translate(${tx}%, ${ty}%) scale(${k})` };
}

export default function Overlay({ src, page, boxes, activeId, onPick, dim = false, alt, focus = null }) {
  const { k, transform } = zoomFor(focus, page);
  const r = (page.width * 0.0105) / Math.sqrt(k); // pins grow a little when zoomed, not k times
  return (
    <div className={`artwork${dim && activeId != null ? " dim" : ""}${focus ? " zoomed" : ""}`}>
      <div className="zoomer" style={{ transform }}>
        <img src={src} alt={alt} draggable="false" />
        <svg viewBox={`0 0 ${page.width} ${page.height}`} preserveAspectRatio="none" aria-hidden="true">
          {boxes.map((b, i) => {
            const [x0, y0, x1, y1] = b.bbox;
            const active = activeId != null && b.id === activeId;
            return (
              <g key={`${b.id}-${i}`} onClick={() => onPick?.(b.id)}>
                <rect
                  className={`${b.className}${active ? (b.activeClass ? ` ${b.activeClass}` : " active") : ""}`}
                  x={x0 - 2}
                  y={y0 - 2}
                  width={x1 - x0 + 4}
                  height={y1 - y0 + 4}
                  rx="2"
                >
                  <title>{b.title}</title>
                </rect>
                {b.showPin !== false && (
                  <g className="pin" style={{ cursor: "pointer" }}>
                    <circle cx={x0 - 2} cy={y0 - 2} r={r} fill={b.pinColour} />
                    <text x={x0 - 2} y={y0 - 2} fontSize={r * 1.15} style={b.pinText ? { fill: b.pinText } : undefined}>
                      {b.pin}
                    </text>
                  </g>
                )}
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}
