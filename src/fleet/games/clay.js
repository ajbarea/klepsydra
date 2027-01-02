// The clay of the hidden box's pictures (#1000), one for its jars, its shelves and the vessels of the months.

/** The clay, by scheme: the jar's line, its glaze and its dark inside, the line of one that is gold (`metal`), the shelf's edge, face and scroll. */
const CLAY = {
  dark: { line: "#c08a63", picked: "#ffe2c4", mark: "#ffe2c4", gold: "#ffd76a", metal: "#f2c758", laurel: "#a9c26b", glaze: "#1d1613", inside: "#0b0908", edge: "#5b4435", face: "#241b16", groove: "#0d0a09", scroll: "#7a5943" }, // raw-ok: painted clay, a picture and not a surface of the app
  light: { line: "#8a5534", picked: "#ffc890", mark: "#1d0f05", gold: "#ffd76a", metal: "#a87a1c", laurel: "#7f9a3f", glaze: "#2a1f1a", inside: "#15100e", edge: "#b08a6e", face: "#d8c3b0", groove: "#4a382d", scroll: "#8d6b54" }, // raw-ok: painted clay, a picture and not a surface of the app
};
export const clay = (light) => CLAY[light ? "light" : "dark"];
