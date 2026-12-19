"use client";

import { useCallback, useEffect, useState } from "react";
import { apiGet, errorMessage } from "@/lib/api";
import type { WalletCardResponse } from "@/lib/types";

const FALLBACK_DISCLAIMER = "Patient-reported — not a medical diagnosis.";

function obsidianUri(vaultName: string, relPath: string, create: boolean): string {
  const file = relPath
    .replace(/\.md$/i, "")
    .split("/")
    .map(encodeURIComponent)
    .join("/");
  const vault = encodeURIComponent(vaultName || "HealthVault");
  return create
    ? `obsidian://new?vault=${vault}&file=${file}`
    : `obsidian://open?vault=${vault}&file=${file}`;
}

export default function WalletCardView() {
  const [data, setData] = useState<WalletCardResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiGet<WalletCardResponse>("/api/card");
      setData(res);
    } catch (err) {
      setData(null);
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const printCard = () => {
    window.print();
  };

  const disclaimer = data?.disclaimer || FALLBACK_DISCLAIMER;

  const editLinks: { label: string; path: string; create: boolean }[] = [];
  if (data) {
    editLinks.push({
      label: "Emergency contacts",
      path: data.contacts_path,
      create: !data.contacts_exists,
    });
    for (const provider of data.providers) {
      editLinks.push({
        label: `Provider: ${provider.name}`,
        path: provider.edit_path,
        create: false,
      });
    }
    for (const medication of data.medications) {
      editLinks.push({
        label: `Medication: ${medication.name}`,
        path: medication.edit_path,
        create: false,
      });
    }
  }

  return (
    <div className="space-y-4">
      <div className="wallet-no-print flex flex-wrap items-center gap-2">
        <h1 className="mr-auto text-2xl font-bold tracking-tight">Emergency wallet card</h1>
        <button
          type="button"
          onClick={printCard}
          disabled={!data}
          className="min-h-11 rounded-xl bg-slate-900 px-4 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
        >
          Print / Save PDF
        </button>
      </div>

      <div aria-live="polite" className="space-y-2">
        {loading ? (
          <div className="wallet-no-print rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
            Loading emergency wallet card…
          </div>
        ) : null}
        {error ? (
          <div className="wallet-no-print rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
            <p>{error}</p>
            <button
              type="button"
              onClick={() => void load()}
              className="mt-2 min-h-11 rounded-xl border border-red-300 bg-white px-4 text-sm font-semibold text-red-800 hover:bg-red-100"
            >
              Try again
            </button>
          </div>
        ) : null}
      </div>

      {data && !loading && !error ? (
        <>
          {data.warnings.length > 0 ? (
            <div
              role="status"
              className="wallet-no-print rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900"
            >
              <p className="font-semibold">Some fields are missing</p>
              <ul className="mt-1 list-disc pl-5 text-xs">
                {data.warnings.map((warning, index) => (
                  <li key={`${warning}-${index}`}>{warning}</li>
                ))}
              </ul>
            </div>
          ) : null}

          <section
            aria-label="Emergency wallet card"
            className="wallet-card mx-auto w-full max-w-[880px] rounded-2xl border-2 border-black bg-white p-5 text-black shadow-sm"
          >
            <header className="flex items-center gap-3 border-b border-red-600 pb-2">
              <svg
                className="wallet-cross h-8 w-8 shrink-0"
                viewBox="0 0 24 24"
                aria-hidden="true"
                focusable="false"
              >
                <rect x="9" y="2" width="6" height="20" rx="1" fill="#dc2626" />
                <rect x="2" y="9" width="20" height="6" rx="1" fill="#dc2626" />
              </svg>
              <h2 className="text-xl font-bold tracking-tight">Emergency health card</h2>
            </header>

            <div className="wallet-grid mt-4 grid gap-4 sm:grid-cols-2">
              <div className="space-y-4">
                <section>
                  <h3 className="text-xs font-bold uppercase tracking-wider text-black">
                    Current medications
                  </h3>
                  {data.medications.length > 0 ? (
                    <ul className="mt-1 space-y-1 text-sm">
                      {data.medications.map((med) => (
                        <li key={`${med.id}-${med.name}`}>
                          <span className="font-semibold">{med.name}</span>
                          {med.dosage ? ` — ${med.dosage}` : ""}
                          {med.frequency ? ` — ${med.frequency}` : ""}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-1 text-sm">No active medications recorded.</p>
                  )}
                </section>

                <section>
                  <h3 className="text-xs font-bold uppercase tracking-wider text-black">
                    Recorded allergies
                  </h3>
                  {data.allergies.length > 0 ? (
                    <ul className="mt-1 flex flex-wrap gap-1.5">
                      {data.allergies.map((allergy) => (
                        <li
                          key={allergy}
                          className="rounded-md border border-black px-2 py-0.5 text-sm font-semibold"
                        >
                          {allergy}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-1 text-sm">
                      None recorded in the vault — confirm at the visit (not a statement of
                      no known allergies).
                    </p>
                  )}
                </section>
              </div>

              <div className="space-y-4">
                <section>
                  <h3 className="text-xs font-bold uppercase tracking-wider text-black">
                    Emergency contacts
                  </h3>
                  {data.emergency_contacts.length > 0 ? (
                    <ul className="mt-1 space-y-1 text-sm">
                      {data.emergency_contacts.map((contact, index) => (
                        <li key={`${contact.name}-${index}`}>
                          <span className="font-semibold">{contact.name}</span>
                          {contact.relation ? ` (${contact.relation})` : ""}
                          {contact.phone ? ` — ${contact.phone}` : " — phone not recorded"}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-1 text-sm">No emergency contacts recorded.</p>
                  )}
                </section>

                <section>
                  <h3 className="text-xs font-bold uppercase tracking-wider text-black">
                    Providers
                  </h3>
                  {data.providers.length > 0 ? (
                    <ul className="mt-1 space-y-1 text-sm">
                      {data.providers.map((provider) => (
                        <li key={`${provider.id}-${provider.name}`}>
                          <span className="font-semibold">{provider.name}</span>
                          {provider.phone ? ` — ${provider.phone}` : " — phone not recorded"}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="mt-1 text-sm">No providers recorded.</p>
                  )}
                </section>
              </div>
            </div>

            <footer className="mt-4 border-t border-black pt-2 text-xs font-semibold">
              {disclaimer}
            </footer>
          </section>

          <section className="wallet-no-print space-y-2">
            <h2 className="text-lg font-bold">Edit relevant notes in Obsidian</h2>
            <ul className="flex flex-wrap gap-2">
              {editLinks.map((link) => (
                <li key={`${link.path}-${link.label}`}>
                  <a
                    href={obsidianUri(data.vault_name, link.path, link.create)}
                    aria-label={`Edit ${link.label} in Obsidian`}
                    className="inline-flex min-h-11 items-center rounded-xl border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-800 hover:bg-slate-50"
                  >
                    {link.label}
                  </a>
                </li>
              ))}
            </ul>
            <p className="text-xs text-slate-500">
              Opens the note in Obsidian for editing. Everything on this card comes from
              your local vault via the Hub.
            </p>
          </section>
        </>
      ) : null}
    </div>
  );
}
