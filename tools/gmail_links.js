// Rebuilds the open Gmail compose body in the final format with real links.
// Edits Bhavuk's own draft only. Run in the Gmail tab after opening the draft (#drafts?compose=<id>).
(async () => {
  const b = [...document.querySelectorAll('div[aria-label="Message Body"]')].filter(e => e.offsetParent)[0];
  if (!b) return 'no visible compose body';
  const t = b.innerText;
  const first = (t.match(/^Hi ([^,]+),/) || [])[1];
  const m = t.match(/came across the (.+?) position at (.+?) and believe/);
  if (!first || !m) return 'could not parse body';
  const div = (txt) => { const d = document.createElement('div'); if (txt) d.textContent = txt; else d.appendChild(document.createElement('br')); return d; };
  const a = (href, txt) => { const x = document.createElement('a'); x.href = href; x.textContent = txt; return x; };
  const li = (label, href, txt) => { const l = document.createElement('li'); l.append(label + ': ', a(href, txt)); return l; };
  const ul = document.createElement('ul');
  ul.append(li('GitHub', 'https://github.com/bhavukj100', 'github.com/bhavukj100'),
            li('Portfolio', 'https://bhavukj100.github.io', 'bhavukj100.github.io'));
  const lk = div(); lk.textContent = ''; lk.append('LinkedIn: ', a('https://www.linkedin.com/in/bhavukj100', 'linkedin.com/in/bhavukj100'));
  b.replaceChildren(
    div(`Hi ${first},`), div(), div('I hope you are doing well.'), div(),
    div(`I came across the ${m[1]} position at ${m[2]} and believe my background aligns well with what you are looking for. I'm interested in this opportunity.`), div(),
    div('I have attached my resume for your review. I would love to connect and discuss the opportunity further!'), ul,
    div(), div('Best regards,'), div('Bhavuk Jain'), div('Phone: 470-929-4575'), lk);
  b.focus();
  const r = document.createRange(); r.selectNodeContents(b); r.collapse(false);
  const s = getSelection(); s.removeAllRanges(); s.addRange(r);
  document.execCommand('insertText', false, ' ');
  await new Promise(x => setTimeout(x, 300));
  document.execCommand('delete');
  await new Promise(x => setTimeout(x, 5000));
  return 'ok: ' + b.querySelectorAll('a').length + ' links';
})()
