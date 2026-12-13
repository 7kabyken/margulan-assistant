const paths = {
  cap: "m2 9 10-5 10 5-10 5-10-5Zm4 2v6c4 3 8 3 12 0v-6m4-2v7",
  chat: "M20 11.5a7.5 7.5 0 0 1-7.5 7.5H4l1.4-4.1A7.5 7.5 0 1 1 20 11.5Z",
  books: "M4 5h14a2 2 0 0 1 2 2v12H6a2 2 0 0 1-2-2Zm4 0v14m3-10h6m-6 4h6",
  spark: "M12 2c0 6 4 10 10 10-6 0-10 4-10 10 0-6-4-10-10-10 6 0 10-4 10-10Z",
  arrow: "M5 12h14m-6-6 6 6-6 6",
  plus: "M12 5v14M5 12h14",
  sources: "M8 4h10v13H8zM5 7v13h10m-4-12h4m-4 4h4",
  menu: "M4 6h16M4 12h16M4 18h16",
};
export function Icon({ name }: { name: keyof typeof paths }) {
  return <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>;
}
