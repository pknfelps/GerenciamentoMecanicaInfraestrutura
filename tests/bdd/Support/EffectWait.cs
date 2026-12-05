namespace Mecanica.Bdd;

internal sealed class EffectWait(TimeSpan? deadline = null, TimeSpan? interval = null)
{
    private readonly TimeSpan deadline = deadline ?? TimeSpan.FromSeconds(30);
    private readonly TimeSpan interval = interval ?? TimeSpan.FromSeconds(1);

    internal async Task<T> UntilAsync<T>(Guid orderId, string expected,
        Func<CancellationToken, Task<T>> probe, Func<T, bool> satisfied, Func<T, string> describe,
        CancellationToken cancellationToken = default)
    {
        using var timeout = new CancellationTokenSource(deadline);
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken, timeout.Token);
        var last = "nenhuma consulta concluída";
        try
        {
            while (true)
            {
                linked.Token.ThrowIfCancellationRequested();
                var observation = await probe(linked.Token).WaitAsync(linked.Token);
                last = describe(observation);
                if (satisfied(observation))
                    return observation;

                await Task.Delay(interval, linked.Token);
            }
        }
        catch (OperationCanceledException) when (timeout.IsCancellationRequested && !cancellationToken.IsCancellationRequested)
        {
            throw new TimeoutException($"order_id={orderId:D} | condição esperada: {expected} | último resultado: {last}");
        }
    }
}
