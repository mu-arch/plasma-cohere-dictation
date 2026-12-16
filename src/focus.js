// Notify only that focus changed. No titles, application names or keystrokes.
workspace.windowActivated.connect(function() {
    callDBus("local.CohereDictation", "/Guard", "local.CohereGuard", "invalidate");
});
callDBus("local.CohereDictation", "/Guard", "local.CohereGuard", "online");
