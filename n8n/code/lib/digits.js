// Numbers on a card or in a profile must be the shop's own, written as the shop wrote them: 15,000 is not 15000, and ١٥ is not 15. A whole number is compared,
// not its digits one by one, so 51000 does not pass because 15000 was typed.
const NUMBER = /\p{Nd}+(?:[.,،٫٬]\p{Nd}+)*/gu;
const numbersIn = (s) => String(s ?? '').match(NUMBER) || [];
// [{field, number}] of the numbers in fields ({name: text}) that appear in none of the sources (a list of texts)
function foreignNumbers(fields, sources) {
  const known = new Set(sources.flatMap(numbersIn));
  const out = [];
  for (const [field, value] of Object.entries(fields)) {
    for (const number of numbersIn(value)) if (!known.has(number)) out.push({ field, number });
  }
  return out;
}
