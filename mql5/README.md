# MQL5 bridge examples

This folder contains a minimal Expert Advisor (`bridge_ea.mq5`) that posts a JSON signal to the local MT5 Bridge at `http://localhost:8001/execute`.

How to use

1. Open MetaTrader 5 -> Tools -> Options -> Expert Advisors.
2. Enable "Allow WebRequest for listed URL" and add `http://localhost:8001` to the allowed list.
3. Open MetaEditor, create a new Expert Advisor and paste/compile `bridge_ea.mq5` (or copy this file into your `MQL5/Experts` folder and compile).
4. Attach the EA to an active chart for the symbol you want to test (e.g., `EURUSD`). The EA sends a single POST on first tick.

API key (optional)

If you enable `MT5_BRIDGE_API_KEY` in the bridge service's environment, the bridge will require clients to send that key in the `X-API-KEY` HTTP header. To use this from the EA, set the `ApiKey` input in the EA to the same value.

Payload format

The EA posts JSON in the form:

```
{ "symbol": "EURUSD", "direction": "buy", "price": 0.0, "size": 0.01 }
```

- `price=0.0` tells the bridge to use the current market price.

Security & testing

- Use a demo account while testing.
- Keep the bridge restricted to localhost or add authentication before exposing it.

Next steps

- If you prefer the EA to send signals continuously or to react to strategy rules, I can update the EA to include strategy hooks and more robust error handling.
- I can also add an authentication header check to the bridge and include the secret in the EA call.
