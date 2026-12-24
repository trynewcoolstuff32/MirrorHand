// SPDX-License-Identifier: FSL-1.1-MIT
/** All pages in the order of the sidebar, in groups. docs/STUDIO.md explains how to add one. */

import about from "./pages/about.js";
import approvals from "./pages/approvals.js";
import clients from "./pages/clients.js";
import devices from "./pages/devices.js";
import doctor from "./pages/doctor.js";
import history from "./pages/history.js";
import overview from "./pages/overview.js";
import settings from "./pages/settings.js";
import skills from "./pages/skills.js";
import usage from "./pages/usage.js";

export const GROUPS = [[overview], [skills, history], [usage, doctor], [devices, clients, approvals, settings], [about]];
export const PAGES = GROUPS.flat();
