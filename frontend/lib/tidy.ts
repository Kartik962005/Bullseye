/** What earlier versions of the site kept in the browser and nothing reads any more. */
const OLD = /^(quote|chart|analysis|fundamentals|market-quotes):|^(index-quotes|bullseye-storage-notice|bullseye:auth-prompt-dismissed|bullseye\.sizing\.v1)$/;

export function tidyStorage() {
  try {
    for (const key of Object.keys(localStorage)) if (OLD.test(key)) localStorage.removeItem(key);
  } catch {
    /* storage blocked: there is nothing to tidy */
  }
}
