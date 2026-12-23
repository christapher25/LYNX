// The data screen's request state, without React. One request at a time: a refresh while one is running is refused, and pressing
// the current tab while it is loading does nothing (no second request). Another tab may still be opened while a request runs: it
// starts a new request that supersedes the running one, whose answer is then discarded (not aborted: the request still completes on
// the network, its answer is never shown). An answer is shown only if it belongs to the newest request and the loader is
// still live: answers that arrive after sign-out (dispose), a tab change, a background drop or a newer request are discarded. Every
// request first clears the old numbers, and every answer (a failure included) replaces them, so old numbers never look current.
import { type ApiState, ENDPOINTS, callApi } from "./client.ts";
import { type PageModel, type PageName, disclaimerOf, pageModel } from "./views.ts";

export type ScreenState = { page: PageName; model: PageModel | null; busy: boolean };
export type Fetcher = (page: PageName) => Promise<ApiState>;

/** The app's fetcher: one GET per page through lib/client.ts with the signed-in session. */
export function apiFetcher(session: { address: string; token: string }): Fetcher {
  return (page) => callApi(ENDPOINTS[page], session.token, session.address);
}

export class PageLoader {
  #seq = 0;
  #live = true;
  #state: ScreenState = { page: "summary", model: null, busy: false };
  #disclaimer: string | null = null;

  readonly fetcher: Fetcher;
  readonly onChange: (s: ScreenState) => void;

  constructor(fetcher: Fetcher, onChange: (s: ScreenState) => void) {
    this.fetcher = fetcher;
    this.onChange = onChange;
  }

  /** The disclaimer the API last sent in this session, for Settings. It is not data about anyone, so a drop keeps it. */
  get disclaimer(): string | null {
    return this.#disclaimer;
  }

  get state(): ScreenState {
    return this.#state;
  }

  #set(next: ScreenState): void {
    this.#state = next;
    this.onChange(next);
  }

  #start(page: PageName): void {
    const mine = ++this.#seq;
    this.#set({ page, model: null, busy: true });
    let pending: Promise<ApiState>;
    try {
      pending = this.fetcher(page);
    } catch {
      pending = Promise.resolve({ kind: "network" });
    }
    void pending
      .catch((): ApiState => ({ kind: "network" }))
      .then((answer) => {
        if (!this.#live || mine !== this.#seq) return;               // late: sign-out, tab change, drop or a newer request
        const model = pageModel(page, answer);
        this.#disclaimer = disclaimerOf(model) ?? this.#disclaimer;
        this.#set({ page, model, busy: false });
      });
  }

  /** Opens a tab. The current tab while it is loading: nothing. Any other case: a new request; a running one is superseded. */
  show(page: PageName): void {
    if (!this.#live || (page === this.#state.page && this.#state.busy)) return;
    this.#start(page);
  }

  /** Refresh the current tab. False (nothing sent) while a request is running or after sign-out. */
  refresh(): boolean {
    if (!this.#live || this.#state.busy) return false;
    this.#start(this.#state.page);
    return true;
  }

  /** Forget the data in memory and any running request (the app was away too long). */
  drop(): void {
    if (!this.#live) return;
    this.#seq++;
    this.#set({ page: this.#state.page, model: null, busy: false });
  }

  /** Load the current tab again after a drop. */
  reload(): boolean {
    return this.refresh();
  }

  /** Sign-out or unmount: every later answer is discarded and no request is sent again. */
  dispose(): void {
    this.#live = false;
    this.#seq++;
  }
}
