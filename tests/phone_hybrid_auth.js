// Clerk is a boundary stub matching @clerk/clerk-js + @clerk/ui portal remount behavior.
window.addEventListener('load', async () => {
  const byId = id => document.getElementById(id);
  const assert = (condition, message) => { if (!condition) throw new Error(message); };
  const waitFor = async (predicate, message) => {
    for (let i = 0; i < 200; i++) {
      if (predicate()) return;
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    throw new Error(message);
  };
  try {
    await waitFor(() => Boolean(byId('hybridClerkPassword')), 'hybrid sign-in form missing');
    const stub = window.__hybridClerkStub;
    assert(stub.mountSignInCalls === 1, `expected 1 initial mountSignIn call, got ${stub.mountSignInCalls}`);

    const passwordInput = byId('hybridClerkPassword');
    passwordInput.value = 'test-password-value';

    // Mid-sign-in Clerk client updates emit with session still null.
    stub.emit({ session: null });
    stub.emit({ session: null });
    await new Promise(resolve => setTimeout(resolve, 50));

    assert(stub.mountSignInCalls === 1, `mountSignIn remounted on signed-out update (${stub.mountSignInCalls})`);
    assert(byId('hybridClerkPassword') === passwordInput, 'password input DOM node was replaced');
    assert(byId('hybridClerkPassword').value === 'test-password-value', 'password input value was cleared');

    // Completing sign-in transitions to signed-in UI and resolves admin access.
    const adminSession = { id: 'sess_admin', getToken: async () => 'admin' };
    stub.emit({ session: adminSession });
    await waitFor(() => byId('adminNavBtn').getClientRects().length > 0, 'admin button did not appear after sign-in');
    assert(stub.unmountSignInCalls === 1, `expected 1 unmountSignIn call, got ${stub.unmountSignInCalls}`);
    assert(stub.mountUserButtonCalls === 1, `expected 1 mountUserButton call, got ${stub.mountUserButtonCalls}`);
    assert(byId('managedAuthStatus').textContent.includes('Signed in'), 'signed-in status missing');

    // Token refresh emissions for the same session must not remount UserButton.
    stub.emit({ session: adminSession });
    await new Promise(resolve => setTimeout(resolve, 50));
    assert(stub.mountUserButtonCalls === 1, `mountUserButton remounted on token refresh (${stub.mountUserButtonCalls})`);

    // Signing out hides Admin, unmounts UserButton, and mounts SignIn once.
    stub.emit({ session: null });
    await waitFor(() => byId('adminNavBtn').getClientRects().length === 0, 'admin button remained visible after sign-out');
    await waitFor(() => Boolean(byId('hybridClerkPassword')), 'sign-in form did not return after sign-out');
    assert(stub.unmountUserButtonCalls === 1, `expected 1 unmountUserButton call, got ${stub.unmountUserButtonCalls}`);
    assert(stub.mountSignInCalls === 2, `expected 2 total mountSignIn calls, got ${stub.mountSignInCalls}`);

    // Subsequent signed-out client updates after sign-out must not remount SignIn again.
    byId('hybridClerkPassword').value = 'second-attempt';
    stub.emit({ session: null });
    await new Promise(resolve => setTimeout(resolve, 50));
    assert(stub.mountSignInCalls === 2, `mountSignIn remounted after sign-out (${stub.mountSignInCalls})`);
    assert(byId('hybridClerkPassword').value === 'second-attempt', 'password cleared on second sign-in attempt');

    document.body.dataset.testResult = 'pass';
  } catch (error) {
    document.body.dataset.testResult = `fail: ${error.message}`;
  }
});
