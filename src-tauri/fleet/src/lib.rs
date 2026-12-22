//! The fleet strip's reader: session files in, an ordered list of sessions
//! out. Kept free of Tauri so its tests run on any machine.

pub mod bounded;
pub mod choice;
pub mod ci;
pub mod clear;
pub mod coalesce;
pub mod cue;
pub mod faces;
pub mod health;
pub mod history;
pub mod hub;
pub mod ledger;
pub mod logfmt;
pub mod lookup;
pub mod needs;
pub mod opacity;
pub mod otel;
pub mod palette;
pub mod phone;
pub mod prefs;
pub mod queue;
pub mod receiver;
pub mod reconcile;
pub mod reply;
pub mod scan;
pub mod session;
pub mod speaking;
pub mod start;
pub mod tabs;
pub mod theme;
pub mod usage;
pub mod view;
pub mod voices;
pub mod watch;
pub mod who;
pub mod wrapup;
