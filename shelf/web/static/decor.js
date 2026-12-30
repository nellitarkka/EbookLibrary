// Shelf Studio decorations: original vector illustrations.
// Each entry: name, base height at size "m" (width comes from the server's DECOR table and equals the
// viewBox width), default tint, and the SVG body. Shapes with class "t" take the chosen tint colour.
window.SHELF_DECOR = {
  plant: { name: "Monstera", h: 96, tint: "#c8643b", svg: `
    <path d="M36 58 C20 40 8 44 6 30 C18 30 30 38 36 58Z" fill="#3f7d4e"/>
    <path d="M36 58 C24 30 30 12 40 4 C46 20 44 40 36 58Z" fill="#4f9159"/>
    <path d="M36 58 C46 36 60 30 68 22 C68 38 56 50 36 58Z" fill="#3f7d4e"/>
    <path d="M36 58 C50 48 64 52 70 46 C66 58 50 62 36 58Z" fill="#5a9a5f"/>
    <path d="M36 58 C26 54 12 58 4 52 C12 46 26 48 36 58Z" fill="#5a9a5f"/>
    <path d="M40 8 L38 50 M10 32 L34 56 M66 25 L38 56" stroke="#2f5f3b" stroke-width="1.2" fill="none" opacity=".6"/>
    <path class="t" d="M16 60 H56 L51 94 H21Z"/>
    <rect class="t" x="13" y="56" width="46" height="9" rx="2"/>
    <rect x="13" y="56" width="46" height="9" rx="2" fill="#000" opacity=".12"/>
    <path d="M21 94 H51 L52 90 H20Z" fill="#000" opacity=".15"/>` },

  cactus: { name: "Cactus", h: 76, tint: "#e6c9a8", svg: `
    <rect x="13" y="8" width="13" height="50" rx="6.5" fill="#4f8f57"/>
    <path d="M13 34 H8 a4 4 0 0 1 -4 -4 V20 a3 3 0 0 1 6 0 V27 H13Z" fill="#4f8f57"/>
    <path d="M26 28 H31 V16 a3 3 0 0 1 6 0 V26 a6 6 0 0 1 -6 6 H26Z" fill="#4f8f57"/>
    <path d="M17 12 V54 M22 12 V54" stroke="#3d7345" stroke-width="1" opacity=".7"/>
    <circle cx="19.5" cy="7" r="4" fill="#e96f92"/><circle cx="19.5" cy="7" r="1.6" fill="#f7c948"/>
    <path class="t" d="M6 52 H33 L30 75 H9Z"/><rect class="t" x="4" y="50" width="31" height="6" rx="1.5"/>
    <rect x="4" y="50" width="31" height="6" rx="1.5" fill="#000" opacity=".1"/>` },

  succulent: { name: "Succulent", h: 44, tint: "#f2efe8", svg: `
    <path d="M24 26 C16 18 6 20 3 14 C12 10 20 16 24 26Z" fill="#7fb59a"/>
    <path d="M24 26 C30 16 42 14 46 10 C46 20 34 24 24 26Z" fill="#7fb59a"/>
    <path d="M24 26 C18 14 20 4 24 1 C28 4 30 14 24 26Z" fill="#9ccbb2"/>
    <path d="M24 27 C14 24 8 28 4 24 C10 20 18 21 24 27Z" fill="#9ccbb2"/>
    <path d="M24 27 C34 22 42 26 46 22 C40 18 30 20 24 27Z" fill="#8cc0a6"/>
    <path class="t" d="M8 26 H40 L36 43 H12Z"/><path d="M8 26 H40 L39.4 29 H8.6Z" fill="#000" opacity=".1"/>` },

  ivy: { name: "Trailing ivy", h: 52, hang: 84, tint: "#ece4d6", svg: `
    <path d="M14 40 C6 70 18 96 10 130 M24 42 C26 80 16 104 22 134 M40 42 C46 72 38 100 44 128 M52 40 C60 64 52 84 58 112"
          stroke="#3c6e45" stroke-width="1.6" fill="none"/>
    ${[[10,58],[16,74],[8,92],[14,110],[10,126],[24,62],[20,82],[25,98],[18,116],[22,132],[42,56],[44,72],[40,90],[45,106],[42,124],[54,52],[58,68],[54,84],[57,100],[58,110]]
      .map(([x, y], i) => `<path d="M${x} ${y} c-6 -2 -7 -8 -2 -10 c1 3 5 3 6 0 c4 3 2 9 -4 10Z" fill="${i % 3 ? "#4f8f57" : "#68a86f"}"/>`).join("")}
    <path d="M10 26 C16 10 30 16 32 26 C40 12 56 16 56 30" fill="#5a9a5f"/>
    <path class="t" d="M6 28 H58 L53 52 H11Z"/><rect class="t" x="4" y="25" width="56" height="7" rx="2"/>
    <rect x="4" y="25" width="56" height="7" rx="2" fill="#000" opacity=".1"/>` },

  vase: { name: "Flowers", h: 92, tint: "#5b8db8", svg: `
    <path d="M23 50 C20 34 12 24 8 16 M23 50 C23 30 24 18 25 8 M23 50 C28 34 36 26 40 18" stroke="#4f7d43" stroke-width="1.8" fill="none"/>
    <g fill="#e96f92">${[0,72,144,216,288].map(a => `<ellipse cx="8" cy="11" rx="3" ry="5" transform="rotate(${a} 8 16)"/>`).join("")}</g>
    <circle cx="8" cy="16" r="2.4" fill="#f7c948"/>
    <g fill="#f4f1ea">${[0,60,120,180,240,300].map(a => `<ellipse cx="25" cy="3" rx="2.6" ry="5" transform="rotate(${a} 25 8)"/>`).join("")}</g>
    <circle cx="25" cy="8" r="2.6" fill="#f7c948"/>
    <g fill="#f3a73b">${[0,72,144,216,288].map(a => `<ellipse cx="40" cy="13" rx="3" ry="5" transform="rotate(${a} 40 18)"/>`).join("")}</g>
    <circle cx="40" cy="18" r="2.4" fill="#b5532f"/>
    <path d="M30 34 C34 30 38 32 38 36" stroke="#4f7d43" stroke-width="1.6" fill="none"/>
    <ellipse cx="36" cy="32" rx="4" ry="2" fill="#5a9a5f" transform="rotate(-30 36 32)"/>
    <path class="t" d="M15 48 H31 C31 56 40 62 40 76 C40 86 33 91 23 91 C13 91 6 86 6 76 C6 62 15 56 15 48Z"/>
    <path d="M12 60 C10 70 10 80 16 86" stroke="#fff" stroke-width="2.5" fill="none" opacity=".35"/>` },

  candles: { name: "Candles", h: 58, glow: true, tint: "#f3ead6", svg: `
    <g class="flame"><ellipse cx="11" cy="17" rx="3" ry="6" fill="#f7c948"/><ellipse cx="11" cy="19" rx="1.4" ry="3" fill="#fff6d5"/></g>
    <g class="flame f2"><ellipse cx="26" cy="5" rx="3" ry="6" fill="#f7c948"/><ellipse cx="26" cy="7" rx="1.4" ry="3" fill="#fff6d5"/></g>
    <g class="flame f3"><ellipse cx="41" cy="23" rx="3" ry="6" fill="#f7c948"/><ellipse cx="41" cy="25" rx="1.4" ry="3" fill="#fff6d5"/></g>
    <path d="M11 22 V25 M26 10 V13 M41 28 V31" stroke="#3a2a1e" stroke-width="1"/>
    <rect class="t" x="4" y="25" width="14" height="33" rx="2"/><rect class="t" x="19" y="13" width="14" height="45" rx="2"/>
    <rect class="t" x="34" y="31" width="14" height="27" rx="2"/>
    <path d="M4 28 q3 4 6 0 q3 5 8 0 M19 16 q4 5 7 0 q3 4 7 0 M34 34 q4 4 7 0 q3 5 7 0" fill="#fff" opacity=".45"/>
    <rect x="4" y="25" width="4" height="33" fill="#000" opacity=".06"/><rect x="19" y="13" width="4" height="45" fill="#000" opacity=".06"/>` },

  lamp: { name: "Desk lamp", h: 96, glow: true, tint: "#2f6f5e", svg: `
    <ellipse cx="35" cy="44" rx="30" ry="9" fill="#ffe7a3" opacity=".35" class="lampglow"/>
    <path class="t" d="M8 40 C8 22 20 14 35 14 C50 14 62 22 62 40Z"/>
    <path d="M8 40 C8 22 20 14 35 14 C26 18 20 26 18 40Z" fill="#fff" opacity=".18"/>
    <rect x="6" y="38" width="58" height="4" rx="2" fill="#c9a24a"/>
    <rect x="33" y="42" width="4" height="40" fill="#c9a24a"/><circle cx="35" cy="12" r="3" fill="#c9a24a"/>
    <path d="M16 96 H54 C54 88 46 84 35 84 C24 84 16 88 16 96Z" fill="#c9a24a"/>
    <path d="M44 84 V70 h3" stroke="#8a6a2a" stroke-width="1.4" fill="none"/>` },

  globe: { name: "Globe", h: 84, tint: "#5b8db8", svg: `
    <circle class="t" cx="28" cy="34" r="22"/>
    <path d="M16 20 c6 -4 12 2 10 8 c-2 6 6 6 4 12 c-2 5 -8 2 -10 7 c-6 -4 -9 -16 -4 -27Z M34 14 c6 0 14 6 14 14 c-4 2 -6 -2 -10 0 c-4 2 -2 -8 -6 -8 c-2 -2 0 -6 2 -6Z M38 42 c4 -2 8 0 9 3 c-2 5 -8 8 -12 8 c0 -4 1 -9 3 -11Z" fill="#7fb07a"/>
    <circle cx="28" cy="34" r="22" fill="none" stroke="#000" stroke-opacity=".12" stroke-width="2"/>
    <ellipse cx="20" cy="24" rx="5" ry="8" fill="#fff" opacity=".2" transform="rotate(30 20 24)"/>
    <path d="M6 34 A22 22 0 0 0 50 40" stroke="#c9a24a" stroke-width="3" fill="none"/>
    <rect x="26" y="58" width="4" height="14" fill="#c9a24a"/>
    <path d="M12 84 H44 C44 76 38 72 28 72 C18 72 12 76 12 84Z" fill="#6e4425"/>` },

  hourglass: { name: "Hourglass", h: 60, tint: "#e7c07a", svg: `
    <rect x="2" y="2" width="26" height="5" rx="1.5" fill="#6e4425"/><rect x="2" y="53" width="26" height="5" rx="1.5" fill="#6e4425"/>
    <rect x="4" y="7" width="2.5" height="46" fill="#8a5a33"/><rect x="23.5" y="7" width="2.5" height="46" fill="#8a5a33"/>
    <path d="M8 8 H22 C22 20 16 24 15 30 C16 36 22 40 22 52 H8 C8 40 14 36 15 30 C14 24 8 20 8 8Z" fill="#dfeef2" opacity=".6"/>
    <path class="t" d="M10 14 H20 C19 22 16 24 15 28 C14 24 11 22 10 14Z"/><path class="t" d="M9 52 C10 44 13 42 15 40 C17 42 20 44 21 52Z"/>
    <path d="M15 30 V40" stroke="#e7c07a" stroke-width=".8"/>` },

  cat: { name: "Sleeping cat", h: 48, tint: "#d9893c", svg: `
    <path class="t" d="M6 46 C2 30 12 16 30 14 C38 13 44 14 50 16 L54 6 L60 14 C64 13 68 13 72 15 L78 6 L80 18 C86 24 86 38 80 46Z"/>
    <path d="M8 44 C6 34 14 26 26 26" stroke="#000" stroke-opacity=".12" stroke-width="5" fill="none"/>
    <path d="M18 18 l3 8 M28 15 l2 8 M38 14 l1 8" stroke="#000" stroke-opacity=".14" stroke-width="2.5" stroke-linecap="round"/>
    <path d="M58 28 q4 3 8 0 M70 28 q4 3 8 0" stroke="#3a2a1e" stroke-width="1.6" fill="none" stroke-linecap="round"/>
    <path d="M68 33 l-1.5 2 h3Z" fill="#e96f92"/>
    <path d="M56 36 h-6 M56 38 l-6 2 M82 36 h6 M82 38 l6 2" stroke="#3a2a1e" stroke-width=".8" opacity=".6"/>
    <path class="t" d="M6 46 C0 46 -2 38 6 36 C12 35 10 42 20 42 L20 46Z"/>
    <path d="M55 8 l2 5 l-4 0Z M78 9 l-1 6 l-3 -1Z" fill="#e9a3a3" opacity=".8"/>
    <path d="M2 46 H84" stroke="#000" stroke-opacity=".15" stroke-width="2"/>` },

  mug: { name: "Coffee mug", h: 48, tint: "#b5532f", svg: `
    <g class="steam"><path d="M12 12 c-4 -4 4 -6 0 -10 M20 12 c-4 -4 4 -6 0 -10" stroke="#fff" stroke-width="2" fill="none" stroke-linecap="round" opacity=".7"/></g>
    <path d="M30 24 h4 a6 6 0 0 1 0 14 h-4" stroke="#000" stroke-opacity=".25" stroke-width="4" fill="none"/>
    <path d="M30 24 h4 a6 6 0 0 1 0 14 h-4" class="tstroke" stroke-width="3" fill="none"/>
    <path class="t" d="M4 16 H32 V40 a7 7 0 0 1 -7 7 H11 a7 7 0 0 1 -7 -7Z"/>
    <ellipse cx="18" cy="16" rx="14" ry="3" fill="#4a2c1a"/>
    <path d="M8 22 V38" stroke="#fff" stroke-width="2.5" opacity=".3" stroke-linecap="round"/>` },

  teapot: { name: "Teapot", h: 52, tint: "#8fb7a8", svg: `
    <path d="M14 26 L2 16 L6 14 L18 22Z" class="t"/><path d="M48 24 C62 20 62 44 48 40" class="tstroke" stroke-width="4" fill="none"/>
    <ellipse class="t" cx="32" cy="34" rx="20" ry="16"/><rect class="t" x="14" y="44" width="36" height="7" rx="3"/>
    <path d="M20 20 H44 C42 14 38 12 32 12 C26 12 22 14 20 20Z" class="t"/><circle cx="32" cy="9" r="3.5" class="t"/>
    <path d="M20 20 H44" stroke="#000" stroke-opacity=".15" stroke-width="2"/>
    <path d="M18 34 C18 28 22 24 26 23" stroke="#fff" stroke-width="2.5" fill="none" opacity=".35"/>
    <path d="M22 36 q5 -5 10 0 q5 5 10 0" stroke="#fff" stroke-width="1.6" fill="none" opacity=".6"/>` },

  frame: { name: "Photo frame", h: 64, tint: "#c9a24a", svg: `
    <path d="M30 62 L40 64 L44 40" stroke="#6e4425" stroke-width="2" fill="none"/>
    <rect class="t" x="2" y="2" width="48" height="60" rx="2"/>
    <rect x="8" y="8" width="36" height="48" fill="#bfe0ef"/>
    <circle cx="34" cy="20" r="5" fill="#f7c948"/>
    <path d="M8 46 L20 32 L28 40 L34 34 L44 44 V56 H8Z" fill="#6f9e68"/><path d="M8 50 L22 40 L44 52 V56 H8Z" fill="#4f7d43"/>
    <rect x="2" y="2" width="48" height="60" rx="2" fill="none" stroke="#000" stroke-opacity=".15" stroke-width="2"/>` },

  painting: { name: "Leaning painting", h: 92, tint: "#3b2a20", svg: `
    <g transform="rotate(-6 42 92)">
      <rect class="t" x="6" y="6" width="74" height="86" rx="2"/>
      <rect x="13" y="13" width="60" height="72" fill="#f3b27a"/>
      <rect x="13" y="13" width="60" height="30" fill="#e98b6a"/>
      <circle cx="52" cy="40" r="10" fill="#fbe3a1"/>
      <path d="M13 62 L30 44 L42 56 L54 46 L73 62 V85 H13Z" fill="#7a5a8c"/>
      <path d="M13 70 L36 56 L73 72 V85 H13Z" fill="#4c3a68"/>
      <rect x="6" y="6" width="74" height="86" rx="2" fill="none" stroke="#000" stroke-opacity=".2" stroke-width="2"/>
    </g>` },

  crystal: { name: "Crystals", h: 40, tint: "#9b7ad1", svg: `
    <path class="t" d="M14 40 L10 14 L18 2 L24 14 L22 40Z" opacity=".95"/>
    <path class="t" d="M24 40 L26 18 L33 10 L38 20 L34 40Z" opacity=".8"/>
    <path class="t" d="M4 40 L4 26 L9 20 L13 28 L12 40Z" opacity=".75"/>
    <path d="M18 2 L16 40 M33 10 L30 40" stroke="#fff" stroke-width="1.2" opacity=".5"/>
    <path d="M14 40 L10 14 L18 2Z" fill="#fff" opacity=".25"/>
    <path d="M0 40 H42" stroke="#8a7b6a" stroke-width="3"/>` },

  clock: { name: "Mantel clock", h: 62, tint: "#7a4a2a", svg: `
    <path class="t" d="M4 60 V30 C4 12 16 4 25 4 C34 4 46 12 46 30 V60Z"/>
    <rect class="t" x="1" y="56" width="48" height="6" rx="2"/><rect x="1" y="56" width="48" height="6" rx="2" fill="#000" opacity=".15"/>
    <circle cx="25" cy="28" r="15" fill="#f6efe0" stroke="#c9a24a" stroke-width="2.5"/>
    ${[0,30,60,90,120,150,180,210,240,270,300,330].map(a => `<rect x="24.4" y="15" width="1.2" height="3" fill="#3a2a1e" transform="rotate(${a} 25 28)"/>`).join("")}
    <path d="M25 28 L25 19 M25 28 L31 31" stroke="#3a2a1e" stroke-width="1.6" stroke-linecap="round"/>
    <circle cx="25" cy="28" r="1.5" fill="#3a2a1e"/>` },

  snowglobe: { name: "Snow globe", h: 54, tint: "#b5532f", svg: `
    <circle cx="22" cy="22" r="20" fill="#dcecf3" opacity=".75"/>
    <path d="M22 8 L30 24 H25 L32 34 H12 L19 24 H14Z" fill="#4f7d43"/><rect x="20" y="34" width="4" height="4" fill="#6e4425"/>
    <path d="M6 36 Q22 30 38 36 Q30 42 22 42 Q14 42 6 36Z" fill="#fff"/>
    ${[[10,14],[32,12],[14,28],[34,26],[26,16],[8,22],[36,18],[18,10]].map(([x, y]) => `<circle cx="${x}" cy="${y}" r="1.1" fill="#fff"/>`).join("")}
    <ellipse cx="14" cy="12" rx="4" ry="6" fill="#fff" opacity=".35" transform="rotate(30 14 12)"/>
    <path class="t" d="M6 40 H38 L42 54 H2Z"/><rect x="2" y="50" width="40" height="4" fill="#000" opacity=".15"/>` },

  vinyl: { name: "Vinyl record", h: 86, tint: "#d94f3d", svg: `
    <circle cx="56" cy="40" r="30" fill="#1c1a19"/><circle cx="56" cy="40" r="22" fill="none" stroke="#333" stroke-width="1"/>
    <circle cx="56" cy="40" r="15" fill="none" stroke="#333" stroke-width="1"/><circle cx="56" cy="40" r="8" fill="#f7c948"/>
    <circle cx="56" cy="40" r="1.6" fill="#1c1a19"/>
    <g transform="rotate(-4 40 86)"><rect class="t" x="2" y="10" width="70" height="76" rx="1.5"/>
      <circle cx="37" cy="44" r="16" fill="#fff" opacity=".85"/><circle cx="37" cy="44" r="6" class="t"/>
      <path d="M8 78 H44" stroke="#fff" stroke-width="3" opacity=".7"/></g>` },

  trophy: { name: "Trophy", h: 62, tint: "#d9ad3c", svg: `
    <path d="M10 10 H2 C2 22 6 26 12 26 M30 10 H38 C38 22 34 26 28 26" class="tstroke" stroke-width="3" fill="none"/>
    <path class="t" d="M8 4 H32 V18 C32 28 26 34 20 34 C14 34 8 28 8 18Z"/>
    <path d="M13 8 V20 C13 25 15 28 17 30" stroke="#fff" stroke-width="2.5" fill="none" opacity=".4"/>
    <rect class="t" x="17" y="34" width="6" height="12"/><rect x="8" y="46" width="24" height="6" rx="1" fill="#6e4425"/>
    <rect x="5" y="52" width="30" height="10" rx="1.5" fill="#4f2f17"/><rect x="13" y="55" width="14" height="4" fill="#d9ad3c" opacity=".8"/>` },

  bookend: { name: "Bookend", h: 74, tint: "#8a8178", svg: `
    <path class="t" d="M2 74 V30 C2 14 14 4 28 4 V74Z"/>
    <path d="M28 4 V74" stroke="#000" stroke-opacity=".18" stroke-width="3"/>
    <path d="M8 66 V32 C8 20 16 12 24 10" stroke="#fff" stroke-width="2.5" fill="none" opacity=".25"/>` },

  starjar: { name: "Jar of stars", h: 56, glow: true, tint: "#f7c948", svg: `
    <rect x="9" y="2" width="18" height="7" rx="2" fill="#8a5a33"/>
    <path d="M8 9 H28 V12 C34 16 34 20 34 28 V48 C34 53 30 55 26 55 H10 C6 55 2 53 2 48 V28 C2 20 2 16 8 12Z" fill="#dcecf3" opacity=".55"/>
    <g class="twinkle">${[[10,30],[22,24],[16,40],[27,38],[12,48],[24,49],[19,32],[8,40]].map(([x, y], i) =>
      `<path class="t" d="M${x} ${y - 3} l1 2 l2 .4 l-1.6 1.4 l.4 2.2 l-1.8 -1 l-1.8 1 l.4 -2.2 l-1.6 -1.4 l2 -.4Z" opacity="${.7 + (i % 3) * .1}"/>`).join("")}</g>
    <path d="M6 20 V46" stroke="#fff" stroke-width="2.5" opacity=".45" stroke-linecap="round"/>` },

  potions: { name: "Potions", h: 60, tint: "#6a4fa3", svg: `
    <rect x="7" y="12" width="6" height="8" fill="#c9b79c"/><rect x="6" y="8" width="8" height="5" rx="1" fill="#8a5a33"/>
    <path d="M7 20 C2 26 0 32 0 40 C0 52 6 58 10 58 C14 58 20 52 20 40 C20 32 18 26 13 20Z" fill="#e2f1f5" opacity=".6"/>
    <path class="t" d="M1 38 C1 52 6 57 10 57 C14 57 19 52 19 38Z"/>
    <rect x="26" y="20" width="10" height="38" rx="2" fill="#e2f1f5" opacity=".6"/><rect x="28" y="14" width="6" height="7" fill="#8a5a33"/>
    <rect x="26" y="34" width="10" height="24" rx="2" fill="#4fa38c"/>
    <path d="M44 30 L40 58 H52 L48 30Z" fill="#e2f1f5" opacity=".6"/><rect x="43" y="24" width="6" height="7" fill="#8a5a33"/>
    <path d="M42 44 L40.2 58 H51.8 L50 44Z" fill="#d9534f"/>
    <path d="M4 40 C4 46 6 50 8 52 M29 24 V50" stroke="#fff" stroke-width="1.5" opacity=".5" fill="none"/>` },

  owl: { name: "Owl", h: 54, tint: "#8a6a4a", svg: `
    <path class="t" d="M6 52 C2 38 4 16 10 8 L14 14 C18 12 22 12 26 14 L30 8 C36 16 38 38 34 52Z"/>
    <path d="M10 52 C8 40 12 30 20 30 C28 30 32 40 30 52Z" fill="#fff" opacity=".22"/>
    ${[[14,36],[20,38],[26,36],[17,44],[23,44]].map(([x, y]) => `<path d="M${x - 2} ${y} q2 2 4 0" stroke="#000" stroke-opacity=".2" fill="none"/>`).join("")}
    <circle cx="14" cy="22" r="6" fill="#f6efe0"/><circle cx="26" cy="22" r="6" fill="#f6efe0"/>
    <circle cx="14" cy="22" r="3" fill="#3a2a1e"/><circle cx="26" cy="22" r="3" fill="#3a2a1e"/>
    <circle cx="15" cy="21" r="1" fill="#fff"/><circle cx="27" cy="21" r="1" fill="#fff"/>
    <path d="M18 27 L20 31 L22 27Z" fill="#e7a23b"/><path d="M4 52 H36" stroke="#4f2f17" stroke-width="3"/>` },

  dragon: { name: "Little dragon", h: 64, tint: "#4f8f57", svg: `
    <path d="M44 30 C52 14 66 10 72 4 C70 18 64 30 52 36Z" class="t" opacity=".75"/>
    <path d="M44 30 C50 22 58 22 64 18" stroke="#000" stroke-opacity=".2" fill="none"/>
    <path class="t" d="M18 62 C8 62 2 56 8 50 C12 46 18 52 22 50"/>
    <path class="t" d="M20 62 C16 44 22 32 34 30 C44 28 52 36 52 48 C52 56 48 62 40 62Z"/>
    <path class="t" d="M30 34 C26 24 28 14 36 10 C44 8 50 12 50 18 C50 24 44 26 40 26 C38 30 36 34 30 34Z"/>
    <path d="M36 10 L34 3 L40 8 M44 9 L45 2 L48 10" class="t"/>
    <circle cx="44" cy="16" r="2.2" fill="#fff"/><circle cx="44.6" cy="16.2" r="1.2" fill="#1c1a19"/>
    <path d="M48 22 q-3 2 -6 1" stroke="#1c1a19" stroke-width=".9" fill="none"/>
    <path d="M30 44 C30 52 34 58 40 58 C44 54 44 46 40 40Z" fill="#f2d48a" opacity=".85"/>
    <path d="M22 62 V56 M28 62 V57 M42 62 V57 M48 62 V56" stroke="#000" stroke-opacity=".2" stroke-width="2"/>
    <path d="M24 34 L20 30 L26 30 M22 40 L17 38 L22 36" class="t" opacity=".9"/>` },

  radio: { name: "Retro radio", h: 52, tint: "#d98c5f", svg: `
    <path d="M58 12 L70 2" stroke="#555" stroke-width="2" stroke-linecap="round"/>
    <rect class="t" x="2" y="12" width="72" height="38" rx="9"/>
    <rect x="2" y="44" width="72" height="6" rx="3" fill="#000" opacity=".12"/>
    <rect x="8" y="18" width="34" height="26" rx="5" fill="#f3e6cf"/>
    ${[22,26,30,34,38].map(y => `<path d="M11 ${y} H39" stroke="#c9b28f" stroke-width="1.4"/>`).join("")}
    <rect x="47" y="18" width="21" height="10" rx="2" fill="#f6efe0"/><path d="M52 23 H63" stroke="#b5532f" stroke-width="1.4"/>
    <circle cx="52" cy="38" r="4.5" fill="#f6efe0"/><circle cx="64" cy="38" r="4.5" fill="#f6efe0"/>` },

  camera: { name: "Vintage camera", h: 40, tint: "#2b2622", svg: `
    <rect x="8" y="4" width="12" height="6" rx="1.5" fill="#bdb6ad"/><rect x="38" y="6" width="9" height="4" rx="1" fill="#bdb6ad"/>
    <rect class="t" x="2" y="9" width="50" height="30" rx="4"/>
    <rect x="2" y="15" width="50" height="17" fill="#bdb6ad" opacity=".9"/>
    <circle cx="27" cy="24" r="12" fill="#3d3833" stroke="#d8d2c9" stroke-width="2"/>
    <circle cx="27" cy="24" r="7" fill="#1c1a19"/><circle cx="24.5" cy="21.5" r="2.2" fill="#fff" opacity=".45"/>
    <rect x="42" y="12" width="6" height="4" rx="1" fill="#e8f2f6"/>` },
};
