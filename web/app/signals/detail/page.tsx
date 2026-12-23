import DetailView from "../../../components/DetailView.tsx";
import { detailQuery } from "../../../lib/detail.ts";
import { loadPage } from "../../../lib/server.ts";

export const dynamic = "force-dynamic";
export const metadata = { title: "Signals details - LYNX" };

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

export default async function SignalsDetailPage({ searchParams }: Props) {
  const params = await searchParams;
  // a bad address asks the API nothing
  return <DetailView list="signals" model={detailQuery(params) ? await loadPage("signals") : null} params={params} />;
}
