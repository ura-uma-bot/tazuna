"""/standings layout (reads state/tournament.toml on every call)."""
from discord import ui

import emojis
import tour
import views
from views import share_row, wrap


def view(shared: bool = False) -> ui.LayoutView:
    t = tour.load()
    if not t:
        return wrap(ui.Container(ui.TextDisplay("Standings are not available yet.")))
    res = tour.compute(t)
    lines = []
    for n, tm in enumerate(res["teams"], 1):
        bonus = f" ({', '.join(tm['bonus'])})" if tm["bonus"] else ""
        lines.append(f"`{n:>2}.` **{tm['name']}** — **{tm['points']}** pts{bonus}")
    by_name = {}
    for o in sorted(views.STORE["global"].outfits.values(), key=lambda o: o["id"], reverse=True):
        by_name[o["name"]] = o["id"]
    eligible = [u for u in res["umas"] if u["eligible"]]
    top = [f"`{n:>2}.` {emojis.of(by_name.get(u['uma']))} {u['uma']} ({u['team']}) — {u['points']}"
           for n, u in enumerate(eligible[:9], 1)]
    need = tour.rules().get("final_min_long")
    cont = ui.Container(ui.TextDisplay(f"## {tour.title('Tournament')} — Standings\n" + ("\n".join(lines) or "—")),
                        ui.Separator(),
                        ui.TextDisplay("### Top 9 Umas (personal points)\n"
                                      + (f"-# Only Umas with Long aptitude {need} or better\n" if need else "")
                                      + ("\n".join(top) or "—")),
                        accent_colour=0xF5C542)
    for item in share_row("ST", shared):
        cont.add_item(item)
    return wrap(cont)
