// SPDX-License-Identifier: FSL-1.1-MIT
//! All tests that need no window. They are one program, because linking one for each file would take longer than the
//! tests themselves.

#[allow(dead_code)]
#[path = "../../examples/play/service.rs"]
mod backend;
mod desk;
#[allow(dead_code)]
#[path = "../../examples/play/server.rs"]
mod server;
#[allow(dead_code)]
#[path = "../../examples/play/writer.rs"]
mod writer;

mod ai_frame;
mod api;
mod app;
mod arrival;
mod card;
mod chat;
mod connect;
mod content;
mod control;
mod drawer;
mod exchange;
mod film;
mod frames;
mod gpu;
mod home;
mod keys;
mod parts;
mod service;
mod shared;
mod title;
mod touch;
mod ui;
