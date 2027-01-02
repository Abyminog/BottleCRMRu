import { beforeEach, describe, expect, it, vi } from 'vitest';

const { post, send } = vi.hoisted(() => ({ post: vi.fn(), send: vi.fn() }));
vi.mock('axios', () => ({ default: { post, isAxiosError: () => false } }));
vi.mock('#lib/server/closed-access.js', () => ({ closedAccess: () => true }));
vi.mock('#lib/server/relay.js', () => ({ relayHeaders: () => ({}) }));
vi.mock('#lib/api-helpers.js', () => ({ apiRequest: send }));

import { actions as login } from '../../routes/(no-layout)/login/+page.server.js';
import { actions as team } from '../../routes/(app)/team/+page.server.js';

function event(fields: Record<string, string>) {
  const request = new Request('https://app.test/', {
    method: 'POST', body: new URLSearchParams(fields)
  });
  return { request, cookies: { set: vi.fn(), delete: vi.fn() } } as any;
}

beforeEach(() => { vi.clearAllMocks(); });

describe('Closed sign-in', () => {
  it('does not expose credentials or establish a session on a challenge', async () => {
    const input = event({login: 'Example', password: 'temporary'});
    post.mockResolvedValueOnce({ status: 202, data: { change_required: true } });
    expect(await login.default(input)).toEqual({ changing: true, login: 'Example' });
    expect(input.cookies.set).not.toHaveBeenCalled();
  });

  it('does not set cookies for malformed session tokens', async () => {
    const input = event({ login: 'Example', password: 'temporary' });
    post.mockResolvedValueOnce({ status: 200, data: { access_token: 'access', refresh_token: 7 } });
    expect(await login.default(input)).toEqual({ error: 'Sign-in unavailable.' });
    expect(input.cookies.set).not.toHaveBeenCalled();
  });

  it('sets only httpOnly session cookies on successful password change', async () => {
    const input = event({login: 'Example', password: 'temporary', new_password: 'replaced', confirm: 'replaced'});
    post.mockResolvedValueOnce({ status: 200, data: { access_token: 'access', refresh_token: 'refresh' } });
    await expect(login.default(input)).rejects.toMatchObject({ status: 303 });
    expect(input.cookies.set).toHaveBeenCalledWith('jwt_access', 'access', expect.objectContaining({ httpOnly: true }));
    expect(input.cookies.set).toHaveBeenCalledWith('jwt_refresh', 'refresh', expect.objectContaining({ httpOnly: true }));
  });

  it('creates a local member and resets the password by user id', async () => {
    const userId = 'c3bdaf0f-2920-4b71-9e2f-cd6777ca1710';
    const member = { login: 'Example', role: 'USER', password: 'temporary' };
    expect(await team.invite(event(member))).toEqual({ invited: 'Example' });
    expect(send.mock.calls[0].slice(0,2)).toEqual(['/users/', {method: 'POST', body: member, quietErrors: true}]);
    expect(await team.resetPassword(event({userId, password: 'new'}))).toEqual({ reset: true });
    expect(send.mock.calls[1].slice(0,2)).toEqual([`/user/${userId}/password/`, {method: 'POST',body: {password:'new'},quietErrors: true}]);
  });
});
