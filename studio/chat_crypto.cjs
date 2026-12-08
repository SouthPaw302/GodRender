const crypto = require('node:crypto');
const fs = require('node:fs');

try {
  const key = process.env.GODRENDER_CHAT_KEY || '';
  if (!/^[a-f0-9]{64}$/i.test(key)) throw Error('Invalid key');
  const {operation, value, id, kind} = JSON.parse(fs.readFileSync(0, 'utf8'));
  const secret = Buffer.from(key, 'hex');
  const context = Buffer.from(`${kind}:${id}`);
  if (operation === 'seal') {
    const nonce = crypto.randomBytes(12);
    const cipher = crypto.createCipheriv('aes-256-gcm', secret, nonce);
    cipher.setAAD(context);
    const data = Buffer.concat([cipher.update(JSON.stringify(value), 'utf8'), cipher.final()]);
    process.stdout.write(JSON.stringify(Buffer.concat([nonce, cipher.getAuthTag(), data]).toString('base64url')));
  } else if (operation === 'open') {
    const packet = Buffer.from(value, 'base64url');
    const cipher = crypto.createDecipheriv('aes-256-gcm', secret, packet.subarray(0, 12));
    cipher.setAAD(context);
    cipher.setAuthTag(packet.subarray(12, 28));
    const data = Buffer.concat([cipher.update(packet.subarray(28)), cipher.final()]);
    process.stdout.write(JSON.stringify(JSON.parse(data.toString('utf8'))));
  } else {
    throw Error('Invalid operation');
  }
} catch {
  process.exitCode = 1;
}
