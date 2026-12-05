using System.Collections.Concurrent;
using System.Globalization;
using System.Net;
using System.Text.Json;
using WireMock;
using WireMock.Matchers;
using WireMock.RequestBuilders;
using WireMock.ResponseBuilders;
using WireMock.Server;
using WireMock.Settings;
using WireMock.Types;
using WireMock.Util;

namespace Mecanica.Bdd;

internal sealed class MercadoPagoStub : IDisposable
{
    private const string OrdersPath = "/v1/orders";
    private const string Currency = "BRL";
    private readonly ConcurrentDictionary<string, Order> orders = new(StringComparer.Ordinal);
    private readonly WireMockServer server;

    internal MercadoPagoStub(string accessToken, string? listenUrl = null)
    {
        server = listenUrl is null
            ? WireMockServer.Start()
            : WireMockServer.Start(new WireMockServerSettings { Urls = [listenUrl] });
        var bearer = new ExactMatcher($"Bearer {accessToken}");
        server.Given(Request.Create().UsingPost().WithPath(OrdersPath).WithHeader("Authorization", bearer))
            .RespondWith(Response.Create().WithCallback(CreateOrder));
        server.Given(Request.Create().UsingGet().WithPath(new RegexMatcher("^/v1/orders/ORD[0-9A-F]{32}$"))
                .WithHeader("Authorization", bearer))
            .RespondWith(Response.Create().WithCallback(ReadOrder));
    }

    internal Uri BaseAddress => new(server.Urls[0].TrimEnd('/') + "/");

    internal async Task<string> ConfirmAsync(Guid chargeId, decimal amount, string currency, HttpClient gateway,
        string webhookSecret, CancellationToken cancellationToken = default)
    {
        if (currency != Currency)
            throw new InvalidOperationException($"A cobrança {chargeId:D} deve estar em {Currency}.");

        var id = IdFor(chargeId);
        var order = orders.AddOrUpdate(id,
            _ => throw new InvalidOperationException($"O simulador não encontrou a cobrança {chargeId:D}."),
            (_, existing) => existing.Amount != amount
                ? throw new InvalidOperationException($"O valor da cobrança {chargeId:D} difere da order simulada.")
                : existing with { PaidAt = existing.PaidAt ?? DateTimeOffset.UtcNow });

        var eventId = $"bdd-{chargeId:N}";
        await MercadoPagoWebhook.SendProcessedAsync(gateway, order.Id, eventId, webhookSecret, cancellationToken);
        return eventId;
    }

    public void Dispose() => server.Dispose();

    private IResponseMessage CreateOrder(IRequestMessage request)
    {
        NewOrder? input;
        try
        {
            input = JsonSerializer.Deserialize<NewOrder>(request.Body ?? "", RequestJson);
        }
        catch (JsonException)
        {
            return Json(HttpStatusCode.BadRequest, new { error = "invalid_body" });
        }

        var keys = request.Headers?
            .Where(header => header.Key.Equals("X-Idempotency-Key", StringComparison.OrdinalIgnoreCase))
            .SelectMany(header => header.Value).ToArray();

        if (input is not { Type: "qr", Config.Qr: { Mode: "dynamic", ExternalPosId.Length: > 0 },
                Transactions.Payments: [{ Amount: var requestedPayment }] } ||
            !Guid.TryParseExact(input.ExternalReference, "D", out var chargeId) || chargeId == Guid.Empty ||
            keys is not [var key] || key != input.ExternalReference ||
            !decimal.TryParse(input.TotalAmount, NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out var amount) ||
            amount <= 0 || amount != decimal.Round(amount, 2) || requestedPayment != input.TotalAmount)
            return Json(HttpStatusCode.BadRequest, new { error = "invalid_order" });

        var id = IdFor(chargeId);
        var order = orders.GetOrAdd(id, _ => new(id, chargeId, amount, input.Config.Qr.ExternalPosId, DateTimeOffset.UtcNow));
        return order.Amount == amount && order.PosId == input.Config.Qr.ExternalPosId
            ? OrderResponse(HttpStatusCode.Created, order)
            : Json(HttpStatusCode.Conflict, new { error = "idempotency_conflict" });
    }

    private IResponseMessage ReadOrder(IRequestMessage request) =>
        request.Path is { } path && orders.TryGetValue(path[(OrdersPath.Length + 1)..], out var order)
            ? OrderResponse(HttpStatusCode.OK, order)
            : Json(HttpStatusCode.NotFound, new { error = "order_not_found" });

    private static IResponseMessage OrderResponse(HttpStatusCode code, Order order)
    {
        var amount = order.Amount.ToString("F2", CultureInfo.InvariantCulture);
        var status = order.PaidAt is null ? "created" : "processed";
        return Json(code, new
        {
            id = order.Id,
            type = "qr",
            external_reference = order.ChargeId.ToString("D"),
            status,
            currency = Currency,
            total_amount = amount,
            total_paid_amount = order.PaidAt is null ? null : amount,
            created_date = order.CreatedAt,
            expiration_time = "PT15M",
            type_response = new { qr_data = $"synthetic-qr-{order.Id}" },
            transactions = new
            {
                payments = order.PaidAt is null ? [] : new[]
                {
                    new
                    {
                        id = $"PAY-{order.Id}",
                        status,
                        status_detail = "accredited",
                        amount,
                        paid_amount = amount,
                        currency = Currency,
                        date_approved = order.PaidAt
                    }
                }
            }
        });
    }

    private static IResponseMessage Json(HttpStatusCode status, object body)
    {
        var response = new ResponseMessage
        {
            StatusCode = (int)status,
            BodyData = new BodyData { BodyAsString = JsonSerializer.Serialize(body), DetectedBodyType = BodyType.String }
        };
        response.AddHeader("Content-Type", "application/json");
        return response;
    }

    private static string IdFor(Guid chargeId) => $"ORD{chargeId:N}".ToUpperInvariant();

    private static readonly JsonSerializerOptions RequestJson = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower
    };

    private sealed record NewOrder(string? Type, string? ExternalReference, string? TotalAmount,
        OrderConfig? Config, OrderTransactions? Transactions);
    private sealed record OrderConfig(QrConfig? Qr);
    private sealed record QrConfig(string? Mode, string? ExternalPosId);
    private sealed record OrderTransactions(RequestedPayment?[]? Payments);
    private sealed record RequestedPayment(string? Amount);
    private sealed record Order(string Id, Guid ChargeId, decimal Amount, string PosId, DateTimeOffset CreatedAt,
        DateTimeOffset? PaidAt = null);
}
