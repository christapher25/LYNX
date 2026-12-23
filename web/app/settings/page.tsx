import Message from "../../components/Message.tsx";
import { loadSettings } from "../../lib/server.ts";
import { APP_VERSION } from "../../lib/views.ts";

export const dynamic = "force-dynamic";
export const metadata = { title: "Settings - LYNX" };

export default async function SettingsPage() {
  const model = await loadSettings();
  return (
    <>
      <h1>Settings</h1>
      {model.kind === "message" ? <Message model={model} /> : null}
      {model.kind !== "settings" ? null : (
        <>
          {model.tier === null ? <p>{model.note}</p> : null}
          <dl className="meta">
            {model.tier !== null ? (
              <>
                <dt>Account tier</dt>
                <dd>{model.tier}</dd>
              </>
            ) : null}
            <dt>Website version</dt>
            <dd>{APP_VERSION}</dd>
          </dl>
          {model.disclaimer !== null ? <p className="disclaimer">{model.disclaimer}</p> : (
            <p>The disclaimer could not be read from the LYNX API. {model.disclaimerNote}</p>
          )}
        </>
      )}
    </>
  );
}
