using System.Globalization;
using System.Net;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text;

namespace Mecanica.Bdd;

internal static class MercadoPagoWebhook
{
    internal static async Task SendProcessedAsync(HttpClient gateway, string resourceId, string eventId,
        string secret, CancellationToken cancellationToken)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(secret);
        var requestId = Guid.NewGuid().ToString("D");
        var timestamp = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds().ToString(CultureInfo.InvariantCulture);
        var manifest = $"id:{resourceId.ToLowerInvariant()};request-id:{requestId};ts:{timestamp};";
        var signature = HMACSHA256.HashData(Encoding.UTF8.GetBytes(secret), Encoding.UTF8.GetBytes(manifest));
        using var request = new HttpRequestMessage(HttpMethod.Post,
            $"webhooks/mercado-pago?data.id={Uri.EscapeDataString(resourceId)}&type=order")
        {
            Content = JsonContent.Create(new { id = eventId, type = "order", action = "order.processed", data = new { id = resourceId } })
        };
        request.Headers.Add("x-request-id", requestId);
        request.Headers.Add("x-signature", $"ts={timestamp},v1={Convert.ToHexStringLower(signature)}");
        using var response = await gateway.SendAsync(request, cancellationToken);
        if (response.StatusCode != HttpStatusCode.OK)
            throw new HttpRequestException(
                $"O webhook da order de teste {resourceId} retornou HTTP {(int)response.StatusCode}.",
                null, response.StatusCode);
    }
}
