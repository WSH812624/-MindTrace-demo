// A busy rejection never reaches the runtime. A transport failure may follow a commit.
export function classifyChatSubmission(status, body) {
    if (status >= 200 && status < 300 && body?.ok === true) return 'accepted';
    if ([400,401,403,409,429].includes(status) || (status === 200 && body?.ok === false)) return 'draft';
    return 'unknown';
}
