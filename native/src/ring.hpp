// Two ring buffers in shared memory, one per direction. One writer and one
// reader each. ring.py is the other side; keep the layout in step with it.
//
// A message is written in full and then published with one store of `head`, so
// a reader never sees half a message, also when the writer dies in between.
#pragma once

#include <atomic>
#include <cstdint>
#include <cstring>
#include <string>
#include <string_view>

namespace coopsync
{
    constexpr uint64_t MAGIC = 0x31474E4952504F43ull; // "COPRING1"
    constexpr uint64_t RING_BYTES = 1u << 20;

    struct Ring
    {
        alignas(64) std::atomic<uint64_t> head; // bytes ever written
        alignas(64) std::atomic<uint64_t> tail; // bytes ever read
        alignas(64) char data[RING_BYTES];

        // All or nothing: false when there is no room for the whole message.
        bool write(std::string_view message)
        {
            const uint64_t at = head.load(std::memory_order_relaxed);
            const uint64_t used = at - tail.load(std::memory_order_acquire);
            if (used > RING_BYTES || message.size() > RING_BYTES - used) return false;
            const uint64_t start = at % RING_BYTES;
            const size_t first = static_cast<size_t>(min(message.size(), RING_BYTES - start));
            std::memcpy(data + start, message.data(), first);
            std::memcpy(data, message.data() + first, message.size() - first);
            head.store(at + message.size(), std::memory_order_release);
            return true;
        }

        // Everything written so far, appended to `out`.
        void read(std::string& out)
        {
            const uint64_t end = head.load(std::memory_order_acquire);
            const uint64_t at = tail.load(std::memory_order_relaxed);
            const uint64_t size = end - at;
            if (size == 0) return;
            if (size <= RING_BYTES)
            {
                const uint64_t start = at % RING_BYTES;
                const size_t first = static_cast<size_t>(min(size, RING_BYTES - start));
                out.append(data + start, first);
                out.append(data, static_cast<size_t>(size) - first);
            }
            tail.store(end, std::memory_order_release);
        }

        void skip()
        {
            tail.store(head.load(std::memory_order_acquire), std::memory_order_release);
        }

      private:
        static uint64_t min(uint64_t a, uint64_t b)
        {
            return a < b ? a : b;
        }
    };

    struct Shared
    {
        alignas(64) std::atomic<uint64_t> magic; // written last, by the game
        std::atomic<uint64_t> starts;            // counts the starts of the game
        Ring toPeer;
        Ring toGame;
    };

    static_assert(std::atomic<uint64_t>::is_always_lock_free);
    static_assert(offsetof(Shared, toPeer) == 64);
    static_assert(offsetof(Ring, data) == 128);
    static_assert(sizeof(Shared) == 64 + 2 * (128 + RING_BYTES));
} // namespace coopsync
