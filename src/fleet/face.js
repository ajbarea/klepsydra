// Point an <img> at a session's face: the 96 px file, or the 192 px one where
// the face is drawn larger than 96 device pixels. SVG faces are one file.
// Only a changed value is written: each write makes the browser choose the image
// again, and Chromium then asks the server for it, on a repaint that changed nothing.
// A face that failed to load is the exception: the next repaint asks for it again.
export function showFace(img, face, face2x, cssPx) {
  const again = img.complete && !img.naturalWidth;
  const want = { sizes: `${Math.ceil(cssPx)}px`, srcset: face === face2x ? "" : `${face} 96w, ${face2x} 192w`, src: face2x };
  for (const [name, value] of Object.entries(want)) if (again || img.getAttribute(name) !== value) img.setAttribute(name, value);
}
