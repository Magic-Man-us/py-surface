import type { Client } from "openapi-fetch";
import { failure, parseManifest, type Schema } from "../client";
import type { paths } from "../generated/api";
import routes from "../generated/endpoints.js";

type Receipt = Schema["Receipt"];
export type Resume = { receipt: Receipt; recovery: Schema["Recovery"] };
const item = routes.draftItem;
const params = ({ id, sequence }: Pick<Receipt, "id" | "sequence">) => ({
  path: { key: id },
  query: { sequence },
});

export function checkpoints(api: Client<paths>) {
  return {
    async list() {
      const { data, error } = await api.GET(routes.drafts);
      if (!data) throw failure(error);
      return data;
    },
    async load(receipt: Receipt) {
      const { data, error } = await api.POST(item, { params: params(receipt) });
      if (!data) throw failure(error);
      parseManifest(data.saved.manifest);
      parseManifest(data.manifest);
      return { receipt, recovery: data };
    },
    async download(receipt: Receipt) {
      const { data, error } = await api.GET(item, { params: params(receipt) });
      if (!data) throw failure(error);
      return data;
    },
    async discard(receipt: Receipt, cleanup = false) {
      const { response, error } = await api.DELETE(item, {
        params: params(receipt),
      });
      // A newer edit or a deletion ended this tab’s ownership. Leave it alone.
      if (!response.ok && !(cleanup && response.status === 409))
        throw failure(error);
    },
    async write(receipt: Receipt | undefined, body: Schema["Draft"]) {
      const put = (
        target: Pick<Receipt, "id" | "sequence"> = {
          id: crypto.randomUUID(),
          sequence: 0,
        },
      ) => api.PUT(item, { params: params(target), body });
      const first = await put(receipt);
      // Two tabs can reopen the same checkpoint. Preserve both edits under distinct IDs.
      const { data, error } =
        receipt && first.response.status === 409 ? await put() : first;
      if (!data) throw failure(error);
      return data;
    },
  };
}
export type Checkpoints = ReturnType<typeof checkpoints>;
