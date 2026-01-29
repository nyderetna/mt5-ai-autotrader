//+------------------------------------------------------------------+
//| bridge_ea.mq5                                                   |
//| Simple Expert Advisor that posts a trade signal to a local HTTP |
//| bridge (http://localhost:8001/execute).                         |
//| Usage: compile in MetaEditor, attach to a chart, ensure the     |
//| bridge URL is allowed in MT5 (Tools -> Options -> Expert        |
//| Advisors -> Allow WebRequest for listed URL).                   |
//+------------------------------------------------------------------+
#property copyright ""
#property link ""
#property version "1.00"
#property strict

input string BridgeUrl = "http://localhost:8001/execute"; // bridge endpoint
input double LotSize = 0.01;                              // lots to request
input string Direction = "buy";                           // buy or sell
input string ApiKey = "";                                 // optional API key to include in X-API-KEY header
input int TimeoutMs = 10000;                              // WebRequest timeout

bool g_sent = false;

string http_post_json(const string url, const string json, const int timeout)
{
    string headers = "Content-Type: application/json\r\n";
    if (StringLen(ApiKey) > 0)
        headers += "X-API-KEY: " + ApiKey + "\r\n";
    char result[];
    // WebRequest returns -1 on error and fills GetLastError
    int res = WebRequest("POST", url, headers, timeout, json, result);
    if (res == -1)
    {
        int err = GetLastError();
        ResetLastError();
        PrintFormat("WebRequest error=%d when POST to %s", err, url);
        return "";
    }
    return CharArrayToString(result);
}

void OnTick()
{
    // send only once for demo purposes
    if (g_sent)
        return;

    // prepare JSON payload; price 0.0 means bridge should use market price
    string payload = "{";
    payload += "\"symbol\":\"" + Symbol() + "\",";
    payload += "\"direction\":\"" + Direction + "\",";
    payload += "\"price\":0.0,";
    payload += "\"size\":" + DoubleToString(LotSize, 2);
    payload += "}";

    PrintFormat("Sending payload to bridge: %s", payload);
    string resp = http_post_json(BridgeUrl, payload, TimeoutMs);
    if (StringLen(resp) > 0)
        PrintFormat("Bridge response: %s", resp);
    else
        Print("No response or error from bridge (check MT5 Options -> Expert Advisors -> Allowed URLs)");

    g_sent = true;
}

// optional cleanup
void OnDeinit(const int reason)
{
    // nothing to cleanup in this simple example
}
