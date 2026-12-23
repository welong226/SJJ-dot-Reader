package com.sjianjun.reader.sync

import okhttp3.Credentials
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

class WebDavClientTest {
    private lateinit var dav: FakeWebDav
    private lateinit var client: WebDavClient
    private val username = "reader"
    private val password = "secret"

    @Before
    fun setUp() {
        dav = FakeWebDav(username, password)
        dav.start()
        client = WebDavClient(dav.baseUrl, username, password, requireHttps = false)
    }

    @After
    fun tearDown() {
        dav.stop()
    }

    @Test
    fun `子路徑上的 MKCOL PUT GET PROPFIND 與 Basic Auth 可用`() {
        client.ensureDirectory("/SJJ-Reader")
        assertTrue(dav.directories.contains("/sjj-dav/SJJ-Reader"))
        assertTrue(client.exists("/SJJ-Reader", directory = true))

        val payload = """{"version":1}""".toByteArray()
        client.upload("/SJJ-Reader/sjj-sync.json", payload)
        assertArrayEquals(payload, client.download("/SJJ-Reader/sjj-sync.json"))
        assertTrue(client.exists("/SJJ-Reader/sjj-sync.json"))
        assertEquals(Credentials.basic(username, password, Charsets.UTF_8), dav.lastAuth)
    }

    @Test
    fun `錯誤密碼會得到帳號或密碼錯誤`() {
        val bad = WebDavClient(dav.baseUrl, username, "wrong", requireHttps = false)
        val error = runCatching { bad.exists("/SJJ-Reader", directory = true) }.exceptionOrNull()
        assertTrue(error is WebDavException)
        assertEquals(401, (error as WebDavException).statusCode)
    }

    private class FakeWebDav(
        private val username: String,
        private val password: String
    ) {
        private val server = ServerSocket(0)
        private val running = AtomicBoolean(true)
        private val pool = Executors.newCachedThreadPool()
        val directories = mutableSetOf("/sjj-dav")
        val files = mutableMapOf<String, ByteArray>()
        @Volatile
        var lastAuth: String? = null
        val baseUrl: String get() = "http://127.0.0.1:${server.localPort}/sjj-dav"

        fun start() {
            pool.execute {
                while (running.get()) {
                    val socket = runCatching { server.accept() }.getOrNull() ?: break
                    pool.execute { handle(socket) }
                }
            }
        }

        fun stop() {
            running.set(false)
            runCatching { server.close() }
            pool.shutdownNow()
        }

        private fun handle(socket: Socket) {
            socket.use { sock ->
                val input = BufferedInputStream(sock.getInputStream())
                val headerBytes = readUntilHeadersEnd(input)
                val headerText = headerBytes.toString(Charsets.ISO_8859_1)
                val lines = headerText.split("\r\n")
                val requestLine = lines.firstOrNull().orEmpty().split(" ")
                val method = requestLine.getOrElse(0) { "" }
                val rawPath = requestLine.getOrElse(1) { "/" }
                val path = rawPath.substringBefore('?').trimEnd('/').ifEmpty { "/" }
                val headers = lines.drop(1).mapNotNull { line ->
                    val idx = line.indexOf(':')
                    if (idx <= 0) null else line.substring(0, idx).trim() to line.substring(idx + 1).trim()
                }.toMap()
                val length = headers.entries.firstOrNull { it.key.equals("Content-Length", true) }?.value?.toIntOrNull() ?: 0
                val body = if (length > 0) input.readNBytes(length) else ByteArray(0)
                lastAuth = headers.entries.firstOrNull { it.key.equals("Authorization", true) }?.value
                val expected = Credentials.basic(username, password, Charsets.UTF_8)
                val (code, responseBody) = if (lastAuth != expected) {
                    401 to ByteArray(0)
                } else {
                    dispatch(method, path, body)
                }
                val reason = when (code) {
                    200 -> "OK"
                    201 -> "Created"
                    207 -> "Multi-Status"
                    401 -> "Unauthorized"
                    404 -> "Not Found"
                    405 -> "Method Not Allowed"
                    else -> "Error"
                }
                val out = sock.getOutputStream()
                val payload = if (code == 207) {
                    """<?xml version="1.0"?><multistatus xmlns="DAV:"/>""".toByteArray()
                } else {
                    responseBody
                }
                val header = buildString {
                    append("HTTP/1.1 $code $reason\r\n")
                    append("Content-Length: ${payload.size}\r\n")
                    append("Connection: close\r\n\r\n")
                }
                out.write(header.toByteArray(Charsets.ISO_8859_1))
                if (payload.isNotEmpty()) out.write(payload)
                out.flush()
            }
        }

        private fun dispatch(method: String, path: String, body: ByteArray): Pair<Int, ByteArray> {
            synchronized(this) {
                return when (method) {
                    "PROPFIND" -> if (directories.contains(path) || files.containsKey(path)) 207 to ByteArray(0) else 404 to ByteArray(0)
                    "MKCOL" -> {
                        if (directories.contains(path)) 405 to ByteArray(0)
                        else {
                            directories.add(path)
                            201 to ByteArray(0)
                        }
                    }
                    "PUT" -> {
                        files[path] = body
                        201 to ByteArray(0)
                    }
                    "GET" -> files[path]?.let { 200 to it } ?: (404 to ByteArray(0))
                    else -> 405 to ByteArray(0)
                }
            }
        }

        private fun readUntilHeadersEnd(input: BufferedInputStream): ByteArray {
            val out = ByteArrayOutputStream()
            var match = 0
            val end = byteArrayOf(13, 10, 13, 10)
            while (true) {
                val b = input.read()
                if (b < 0) break
                out.write(b)
                match = if (b.toByte() == end[match]) match + 1 else if (b == 13) 1 else 0
                if (match == 4) break
            }
            return out.toByteArray()
        }
    }
}
