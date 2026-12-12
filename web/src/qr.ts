// A QR code hides where it leads. Phones whose browser can read one (Chrome on Android) read it here, on the phone, so the
// link is checked like any pasted link and is never opened. Where the browser cannot, the picture is sent as before.
type Detector = { detect(source: ImageBitmap): Promise<{ rawValue: string }[]> };
type DetectorClass = { new (o: { formats: string[] }): Detector; getSupportedFormats(): Promise<string[]> };

/** The web addresses in what the codes say, each once. Other content (a Wi-Fi password, a contact) is left alone. */
export function webLinks(values: string[]): string[] {
  return [...new Set(values.map((v) => v.trim()).filter((v) => /^https?:\/\/\S+$/i.test(v) && v.length <= 1000))];
}

/** The text box with the new links added below what is there; a link already typed is not repeated. */
export function withLinks(text: string, links: string[]): string {
  const add = links.filter((l) => !text.includes(l));
  return add.length ? [text.trim(), ...add].filter(Boolean).join("\n").slice(0, 4000) : text;
}

export async function qrLinks(files: File[]): Promise<string[]> {
  const Class = (globalThis as unknown as { BarcodeDetector?: DetectorClass }).BarcodeDetector;
  if (!Class) return [];
  try {
    if (!(await Class.getSupportedFormats()).includes("qr_code")) return [];
    const reader = new Class({ formats: ["qr_code"] });
    const found: string[] = [];
    for (const f of files) {
      const picture = await createImageBitmap(f);
      found.push(...(await reader.detect(picture)).map((c) => c.rawValue));
      picture.close();
    }
    return webLinks(found);
  } catch {
    return [];   // an unreadable picture still goes to the normal check
  }
}
