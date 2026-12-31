// Native window-control colours for each app theme, and theme name normalisation.
const THEMES = {
  classic: { overlay: "#fdf1ef", symbol: "#5b4a52" },
  ocean: { overlay: "#eef8f5", symbol: "#173943" },
  plum: { overlay: "#1f1826", symbol: "#f6eefa" },
  sepia: { overlay: "#f5ecdb", symbol: "#3d2c1c" },
  newyear: { overlay: "#0e1219", symbol: "#f4efe3" },
};

function normalize(name) {
  if (name === "halloween" || name === "midnight") return "plum";
  return Object.prototype.hasOwnProperty.call(THEMES, name) ? name : "classic";
}

function palette(name) {
  return THEMES[normalize(name)];
}

module.exports = { THEMES, normalize, palette };
