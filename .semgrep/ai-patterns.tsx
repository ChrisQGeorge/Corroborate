declare const html: string;
declare const DOMPurify: { sanitize(s: string): string };

// ruleid: air-19-dangerous-html-nonliteral
export const A = <div dangerouslySetInnerHTML={{ __html: html }} />;
// ok: air-19-dangerous-html-nonliteral
export const B = <div dangerouslySetInnerHTML={{ __html: "<b>x</b>" }} />;
// ok: air-19-dangerous-html-nonliteral
export const C = <div dangerouslySetInnerHTML={{ __html: DOMPurify.sanitize(html) }} />;
