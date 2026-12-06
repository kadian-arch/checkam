// small line icons for buttons: each one shows what the button does. They take the text colour, so they work in dark, light and Data saver.
const PATHS = {
  share: "M4 12v7a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-7 M12 3v12 M7 8l5-5 5 5",
  seal: "M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6z M9 12l2 2 4-4",
  again: "M20 12a8 8 0 1 1-2.34-5.66 M20 4v5h-5",
  give: "M4 11h16v9H4z M3 7h18v4H3z M12 7v13 M12 7C10.5 4 7 4 7 6s3 1 5 1z M12 7c1.5-3 5-3 5-1s-3 1-5 1z",
  flag: "M5 21V4 M5 4h11l-2 4 2 4H5",
  copy: "M9 9h11v11H9z M5 15H4V4h11v1",
  download: "M12 4v11 M7 10l5 5 5-5 M5 20h14",
  phone: "M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a1 1 0 0 1-1 1A16 16 0 0 1 4 5a1 1 0 0 1 1-1z",
  chat: "M4 20l1.5-4A8 8 0 1 1 8 19z",
  pay: "M3 7h15a2 2 0 0 1 2 2v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z M3 7l12-3v3 M16 13h1",
  lock: "M7 11V8a5 5 0 0 1 10 0v3 M6 11h12v9H6z",
} as const;

export type IconName = keyof typeof PATHS;

export default function Icon({ name }: { name: IconName }) {
  return <svg className="ico" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d={PATHS[name]} /></svg>;
}
