import { permanentRedirect } from 'next/navigation';

/** Rules are saved from an answer on the Ask page now; old bookmarks still land there. */
export default function Page() {
  permanentRedirect('/ask-ai');
}
